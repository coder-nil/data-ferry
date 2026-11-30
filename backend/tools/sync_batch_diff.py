#!/usr/bin/env python
"""按主键差集做「快速补数」同步:只插入目标库缺失的行,不做整批 INSERT IGNORE。

背景
----
data-ferry 原有的同步逻辑会对整批数据逐批执行 INSERT IGNORE:先把源库
WHERE 命中的全部行捞出来,再一条条往目标库塞,已存在的行靠主键冲突被忽略。
当批次很大(百万级)时,绝大多数行都是"回捞一遍再被忽略",非常慢。

本脚本换一种思路:
1. 先用 COUNT / MAX(主键) 算出目标库"已存在(将被忽略)"的数量;
2. 再只把源库中主键大于目标库当前最大主键的"尾巴"行捞出来,直接 INSERT;
3. 按主键 keyset 分页续跑,中断后重跑会自动从目标库当前最大主键继续,天然可恢复。

安全性
------
- 源库只做 SELECT(可用只读账号);
- 默认先做一致性校验:只有当"源命中行数 - 尾巴行数 == 目标命中行数"时
  (即目标库是源库的一个完整前缀)才允许写入,否则中止,避免漏插/错插;
- --dry-run 只统计不写入。

用法
----
    # 先干跑,只看"忽略多少 / 待同步多少"
    python tools/sync_batch_diff.py --source 23 --target 20 \
        --table bill_ar_charge_detail --where "batch_id=1795703112211" --dry-run

    # 真正同步
    python tools/sync_batch_diff.py --source 23 --target 20 \
        --table bill_ar_charge_detail --where "batch_id=1795703112211"
"""
from __future__ import annotations

import argparse
import base64
import sqlite3
import sys
import time
from pathlib import Path

import pymysql


DB_PATH = Path(__file__).resolve().parent.parent / "data_ferry.db"


def load_connection(conn_id: int) -> dict:
    """从 data_ferry.db 里读取数据源配置(密码为 base64 简单混淆)"""
    c = sqlite3.connect(str(DB_PATH))
    c.row_factory = sqlite3.Row
    row = c.execute(
        "SELECT id, name, db_type, env_tag, host, port, user, password, db_name, charset "
        "FROM connections WHERE id = ?",
        (conn_id,),
    ).fetchone()
    c.close()
    if not row:
        raise SystemExit(f"数据源 id={conn_id} 不存在")
    d = dict(row)
    if d["db_type"] != "mysql":
        raise SystemExit(f"数据源 id={conn_id} 类型为 {d['db_type']},本脚本仅支持 mysql")
    d["password"] = base64.b64decode(d["password"]).decode() if d["password"] else ""
    return d


def connect(cfg: dict):
    return pymysql.connect(
        host=cfg["host"], port=cfg["port"] or 3306, user=cfg["user"],
        password=cfg["password"], database=cfg["db_name"],
        charset=cfg["charset"] or "utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        connect_timeout=30, read_timeout=600, write_timeout=600,
    )


def get_pk_column(cur, table: str) -> str:
    cur.execute(
        "SELECT COLUMN_NAME FROM information_schema.KEY_COLUMN_USAGE "
        "WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = %s "
        "AND CONSTRAINT_NAME = 'PRIMARY' ORDER BY ORDINAL_POSITION",
        (table,),
    )
    cols = [r["COLUMN_NAME"] for r in cur.fetchall()]
    if not cols:
        raise SystemExit(f"表 {table} 没有主键,无法用主键差集方式同步")
    if len(cols) > 1:
        raise SystemExit(f"表 {table} 是复合主键 {cols},本脚本暂不支持")
    return cols[0]


def get_columns(cur, table: str) -> list[str]:
    cur.execute(f"SHOW COLUMNS FROM `{table}`")
    return [r["Field"] for r in cur.fetchall()]


def count(cur, table: str, where: str | None, params=None) -> int:
    sql = f"SELECT COUNT(*) AS n FROM `{table}`"
    if where:
        sql += f" WHERE {where}"
    if params:
        cur.execute(sql, params)
    else:
        cur.execute(sql)
    return cur.fetchone()["n"]


def scalar(cur, sql: str, params=None):
    cur.execute(sql, params or ())
    row = cur.fetchone()
    return list(row.values())[0] if row else None


def record_history(src: dict, dst: dict, table: str, where: str | None, *,
                   source_count, target_before, target_after,
                   rows_copied: int, rows_ignored: int, duration_ms: int,
                   status: str, error: str | None):
    """把本次结果写入 sync_history,让 Web 端"历史记录"可见"""
    c = sqlite3.connect(str(DB_PATH))
    try:
        c.execute(
            """INSERT INTO sync_history (
                source_id, target_id, source_name, target_name,
                source_db_type, target_db_type, table_name, target_table,
                where_clause, source_count, target_count_before, target_count_after,
                rows_copied, rows_ignored, duration_ms, status, error_message
            ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (src["id"], dst["id"], src["name"], dst["name"],
             src["db_type"], dst["db_type"], table, table, where,
             source_count, target_before, target_after,
             rows_copied, rows_ignored, duration_ms, status, error),
        )
        c.commit()
    finally:
        c.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="按主键差集快速补数同步")
    ap.add_argument("--source", type=int, required=True, help="源数据源 id")
    ap.add_argument("--target", type=int, required=True, help="目标数据源 id")
    ap.add_argument("--table", required=True)
    ap.add_argument("--where", default=None, help="两边共用的过滤条件,如 batch_id=xxx")
    ap.add_argument("--batch-size", type=int, default=2000)
    ap.add_argument("--dry-run", action="store_true", help="只统计不写入")
    ap.add_argument("--limit", type=int, default=None, help="最多同步多少行(用于抽样试跑)")
    ap.add_argument("--force", action="store_true", help="跳过一致性校验(目标非源前缀时也强行补)")
    ap.add_argument("--no-history", action="store_true", help="不写 sync_history")
    args = ap.parse_args()

    src = load_connection(args.source)
    dst = load_connection(args.target)
    print("=" * 68)
    print("快速补数同步(按主键差集,只插缺失行)")
    print("=" * 68)
    print(f"源  : [{src['id']}] {src['name']}  {src['host']}:{src['port']}/{src['db_name']}")
    print(f"目标: [{dst['id']}] {dst['name']}  {dst['host']}:{dst['port']}/{dst['db_name']}")
    print(f"表  : {args.table}")
    print(f"条件: {args.where or '(无)'}")
    print("-" * 68)

    sc = connect(src)
    dc = connect(dst)
    start = time.time()
    status, err = "success", None
    copied = 0
    source_count = target_before = target_after = None
    ignored = 0
    try:
        with sc.cursor() as scur:
            pk = get_pk_column(scur, args.table)
            cols = get_columns(scur, args.table)
            source_count = count(scur, args.table, args.where)
        with dc.cursor() as dcur:
            get_pk_column(dcur, args.table)  # 目标表也校验主键一致
            target_before = count(dcur, args.table, args.where)
            target_max = (
                scalar(dcur, f"SELECT MAX(`{pk}`) AS m FROM `{args.table}`"
                             + (f" WHERE {args.where}" if args.where else ""))
            )

        with sc.cursor() as scur:
            if target_max is not None:
                tail_where = (f"({args.where}) AND `{pk}` > %s" if args.where
                              else f"`{pk}` > %s")
                tail_count = count(scur, args.table, tail_where, (target_max,))
            else:
                tail_count = source_count

        ignored = source_count - tail_count
        print(f"主键            : {pk}")
        print(f"源命中行数      : {source_count:,}")
        print(f"目标已存在(忽略): {target_before:,}  (目标当前最大 {pk} = {target_max})")
        print(f"待同步(缺失)    : {tail_count:,}")

        # 一致性校验:目标必须是源的一个完整前缀,否则差集 ≠ "id>max 的尾巴"
        if ignored != target_before:
            msg = (f"目标库不是源库的完整前缀:源命中 {source_count:,} - 尾巴 {tail_count:,}"
                   f" = {ignored:,},但目标命中 {target_before:,} 对不上")
            if not args.force:
                print("\n[中止] " + msg)
                print("说明:缺失行并非单纯集中在主键尾部,可能存在中间空洞。")
                print("请先人工核对,或加 --force 强制按主键尾部补数。")
                status, err = "failed", msg
                return 2
            print("\n[警告] " + msg + " —— 已按 --force 继续")

        if args.dry_run:
            print("\n[dry-run] 未写入任何数据。")
            return 0

        cols_str = ", ".join(f"`{c}`" for c in cols)
        ph = ", ".join(["%s"] * len(cols))
        insert_sql = f"INSERT INTO `{args.table}` ({cols_str}) VALUES ({ph})"

        cursor = target_max
        to_copy = tail_count if args.limit is None else min(tail_count, args.limit)
        print(f"\n开始写入(批大小 {args.batch_size},最多 {to_copy:,} 行)...")
        t0 = time.time()
        while True:
            if args.limit is not None and copied >= args.limit:
                break
            limit = args.batch_size
            if args.limit is not None:
                limit = min(limit, args.limit - copied)
            where_parts = [c for c in (args.where, f"`{pk}` > %s" if cursor is not None else None) if c]
            where_sql = " AND ".join(where_parts) if where_parts else ""
            sql = f"SELECT {cols_str} FROM `{args.table}`"
            if where_sql:
                sql += f" WHERE {where_sql}"
            sql += f" ORDER BY `{pk}` LIMIT {int(limit)}"
            with sc.cursor() as scur:
                scur.execute(sql, (cursor,) if cursor is not None else ())
                rows = scur.fetchall()
            if not rows:
                break
            values = [tuple(r[c] for c in cols) for r in rows]
            with dc.cursor() as dcur:
                dcur.executemany(insert_sql, values)
                dc.commit()
            copied += len(rows)
            cursor = rows[-1][pk]
            elapsed = time.time() - t0
            rate = int(copied / elapsed) if elapsed > 0 else 0
            pct = (copied / to_copy * 100) if to_copy else 100
            eta = int((to_copy - copied) / rate) if rate > 0 else 0
            print(f"  已写入 {copied:,}/{to_copy:,} ({pct:5.1f}%)  {rate:,} 行/秒  ETA {eta}s",
                  end="\r", flush=True)
        print()

        with dc.cursor() as dcur:
            target_after = count(dcur, args.table, args.where)
        print(f"\n完成:新插入 {copied:,} 行,忽略(已存在){ignored:,} 行")
        print(f"目标行数 {target_before:,} -> {target_after:,}(源 {source_count:,})")
    except KeyboardInterrupt:
        status, err = "failed", "用户中断"
        print("\n[中断] 已插入的行已提交;重跑会自动从目标当前最大主键续跑。")
    except Exception as e:  # noqa: BLE001
        status, err = "failed", f"{type(e).__name__}: {e}"
        print(f"\n[失败] {err}")
    finally:
        duration_ms = int((time.time() - start) * 1000)
        sc.close()
        dc.close()
        if not args.dry_run and not args.no_history:
            try:
                record_history(
                    src, dst, args.table, args.where,
                    source_count=source_count, target_before=target_before,
                    target_after=target_after, rows_copied=copied,
                    rows_ignored=ignored, duration_ms=duration_ms,
                    status=status, error=err,
                )
                print("已写入 sync_history")
            except Exception as e:  # noqa: BLE001
                print(f"[警告] 写 sync_history 失败: {e}")
    return 0 if status == "success" else 1


if __name__ == "__main__":
    sys.exit(main())
