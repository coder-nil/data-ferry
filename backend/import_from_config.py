"""从 config.py 导入数据库配置到 SQLite 数据源配置表

支持：
1. 解析当前启用的 SOURCE_DB 和 TARGET_DB
2. 解析所有被注释掉的 SOURCE_DB 和 TARGET_DB 配置
3. 自动去重（按 host + port + user + database 组合）
4. 自动识别环境标签（dev/test/staging/prod）
"""
import sys
import os
import re
import sqlite3
import base64
import ast
from pathlib import Path
from typing import List, Dict, Tuple, Optional


# 添加项目根目录到路径
sys.path.insert(0, str(Path(__file__).parent.parent.parent))


def encode_password(pwd: str) -> str:
    """密码简单混淆（与 ConnectionService 保持一致）"""
    if not pwd:
        return ""
    return base64.b64encode(pwd.encode()).decode()


def decode_password(encoded: str) -> str:
    """密码解码"""
    if not encoded:
        return ""
    try:
        return base64.b64decode(encoded.encode()).decode()
    except Exception:
        return ""


def get_db_path():
    """获取数据库路径"""
    return Path(__file__).parent / "data_ferry.db"


def parse_commented_dict(text: str) -> Optional[Dict]:
    """解析被注释的字典字符串，返回 dict"""
    # 去掉注释符号 # 和空白
    text = re.sub(r'^\s*#\s*', '', text, flags=re.MULTILINE)
    # 提取字典部分（第一个 { 到匹配的 }）
    start = text.find('{')
    if start == -1:
        return None
    # 找到匹配的右括号
    depth = 0
    end = -1
    for i in range(start, len(text)):
        if text[i] == '{':
            depth += 1
        elif text[i] == '}':
            depth -= 1
            if depth == 0:
                end = i + 1
                break
    if end == -1:
        return None
    dict_str = text[start:end]
    try:
        # 使用 ast.literal_eval 安全求值
        return ast.literal_eval(dict_str)
    except (ValueError, SyntaxError):
        return None


def extract_all_configs(config_path: Path) -> Tuple[List[Dict], List[Dict]]:
    """
    从 config.py 提取所有 SOURCE_DB 和 TARGET_DB 配置
    返回 (sources, targets)，每个元素为 {'config': {...}, 'comment': '...', 'is_active': bool}
    """
    content = config_path.read_text(encoding='utf-8')
    lines = content.split('\n')
    
    sources = []
    targets = []
    
    i = 0
    while i < len(lines):
        line = lines[i]
        
        # 检测 SOURCE_DB 或 TARGET_DB 关键字（行首，去掉 # 后）
        stripped = re.sub(r'^\s*#?\s*', '', line)
        
        match_var = re.match(r'(SOURCE_DB|TARGET_DB)\s*=', stripped)
        if match_var:
            var_name = match_var.group(1)
            is_commented = line.lstrip().startswith('#')
            
            # 收集该配置的所有行（直到字典结束）
            config_lines = []
            j = i
            while j < len(lines):
                line_j = lines[j]
                config_lines.append(line_j)
                # 检查是否包含闭合大括号
                stripped_j = re.sub(r'^\s*#?\s*', '', line_j)
                if '}' in stripped_j:
                    break
                j += 1
            
            config_text = '\n'.join(config_lines)
            config_dict = parse_commented_dict(config_text)
            
            if config_dict:
                entry = {
                    'config': config_dict,
                    'is_commented': is_commented,
                    'var_name': var_name,
                }
                if var_name == 'SOURCE_DB':
                    sources.append(entry)
                else:
                    targets.append(entry)
            
            i = j + 1
            continue
        
        i += 1
    
    return sources, targets


def config_fingerprint(config: Dict) -> Tuple:
    """生成配置的唯一指纹（用于去重）"""
    return (
        config.get('host'),
        config.get('port'),
        config.get('user'),
        config.get('database'),
    )


def guess_env_tag(database: str) -> str:
    """根据数据库名推断环境标签"""
    database_lower = database.lower()
    if 'prod' in database_lower or 'product' in database_lower:
        return 'prod'
    elif 'test' in database_lower:
        return 'test'
    elif 'staging' in database_lower or 'pre' in database_lower or 'gray' in database_lower:
        return 'staging'
    else:
        return 'dev'


def name_exists(db_path: str, name: str) -> bool:
    """检查名称是否已存在（用于防止重复导入）"""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    cur.execute("SELECT id FROM connections WHERE name = ?", (name,))
    exists = cur.fetchone() is not None
    conn.close()
    return exists


def make_connection_name(config: Dict, is_commented: bool) -> str:
    """生成数据源名称（不区分源/目标）"""
    db_name = config.get('database', 'unknown')
    env = guess_env_tag(db_name)
    status = "[历史]" if is_commented else ""
    return f"MySQL-{env}-{db_name}{status}"


def import_connection(db_path: str, name: str, db_config: dict, env_tag: str, description: str = "") -> int:
    """导入单个数据库配置"""
    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    
    # 检查名称是否已存在
    cur.execute("SELECT id, name FROM connections WHERE name = ?", (name,))
    existing = cur.fetchone()
    
    if existing:
        print(f"  ⚠️  名称 '{name}' 已存在 (id={existing[0]})，跳过")
        conn.close()
        return existing[0]
    
    # 插入新配置
    cur.execute("""
        INSERT INTO connections (
            name, db_type, env_tag, host, port, user, password,
            db_name, charset, description
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        name,
        "mysql",
        env_tag,
        db_config.get("host"),
        db_config.get("port"),
        db_config.get("user"),
        encode_password(db_config.get("password", "")),
        db_config.get("database"),
        db_config.get("charset", "utf8mb4"),
        description,
    ))
    
    conn.commit()
    new_id = cur.lastrowid
    conn.close()
    
    status = "[历史]" if "[历史]" in name else "[当前]"
    print(f"  ✅ {status} 已导入: {name} (id={new_id})")
    return new_id


def main():
    """主函数"""
    db_path = get_db_path()
    config_path = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).parent.parent.parent / "config.py"
    
    print("=" * 70)
    print("ETL 配置导入工具 - 解析 config.py 中所有配置（不区分源/目标）")
    print("=" * 70)
    print(f"config.py 路径: {config_path}")
    print(f"数据库路径:   {db_path}")
    print()
    
    if not db_path.exists():
        print(f"❌ 数据库文件不存在: {db_path}")
        return
    
    # 解析 config.py 中所有配置
    sources, targets = extract_all_configs(config_path)
    
    # 统计
    total_sources = len(sources)
    total_targets = len(targets)
    active_sources = [s for s in sources if not s['is_commented']]
    commented_sources = [s for s in sources if s['is_commented']]
    active_targets = [t for t in targets if not t['is_commented']]
    commented_targets = [t for t in targets if t['is_commented']]
    
    print(f"📊 解析结果:")
    print(f"   SOURCE_DB 总数: {total_sources} (启用: {len(active_sources)}, 注释: {len(commented_sources)})")
    print(f"   TARGET_DB 总数: {total_targets} (启用: {len(active_targets)}, 注释: {len(commented_targets)})")
    print()
    
    # 合并 SOURCE_DB 和 TARGET_DB，并按连接指纹去重
    # （同一个连接在数据源配置中只需保留一条记录）
    all_items = sources + targets
    
    seen: Dict[Tuple, Dict] = {}
    for item in all_items:
        fp = config_fingerprint(item['config'])
        # 优先保留未注释的（当前生效的）版本
        if fp not in seen or (not item['is_commented'] and seen[fp]['is_commented']):
            seen[fp] = item
    
    unique_items = list(seen.values())
    
    print("-" * 70)
    print("开始导入...")
    print("-" * 70)
    
    # 导入所有去重后的配置
    print(f"\n📥 唯一连接配置 ({len(unique_items)} 个，按 host+port+user+database 去重):")
    for item in unique_items:
        config = item['config']
        is_commented = item['is_commented']
        db_name = config.get('database', 'unknown')
        env_tag = guess_env_tag(db_name)
        
        # 生成名称并检查
        name = make_connection_name(config, is_commented)
        if name_exists(str(db_path), name):
            print(f"  ⏭️  跳过（同名已存在）: {name}")
            continue
        
        description = (
            f"从 config.py 自动导入 - {env_tag} 环境"
            + (" [历史/注释配置]" if is_commented else " [当前生效配置]")
        )
        import_connection(str(db_path), name, config, env_tag, description)
    
    print()
    print("-" * 70)
    print("✅ 导入完成！")
    print("-" * 70)
    
    # 显示当前所有 MySQL 配置
    print("\n📊 当前 MySQL 数据源列表：")
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    cur = conn.cursor()
    cur.execute("""
        SELECT id, name, env_tag, host, port, user, db_name, description
        FROM connections
        WHERE db_type = 'mysql'
        ORDER BY env_tag, id
    """)
    
    for row in cur.fetchall():
        print(f"  [{row['id']}] {row['env_tag']:6} | {row['db_name']}")
        print(f"       {row['host']}:{row['port']}")
        print(f"       user: {row['user']}")
        print(f"       {row['name']}")
        print(f"       📝 {row['description']}")
        print()
    
    conn.close()


if __name__ == "__main__":
    main()
