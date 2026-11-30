# 数渡 · 数据同步工具

数渡是一款网页版数据同步工具，基于 FastAPI、React 和 Ant Design。它支持可视化管理多环境、多类型的数据库连接，比较表字段差异，在同步前预览数据，并通过 SSE 实时查看同步进度。

## 特性

- **多数据库类型支持**：MySQL、PostgreSQL、SQL Server、Oracle、SQLite
- **多环境标签管理**：开发（dev）、测试（test）、预发布（staging）、生产（prod）
- **字段差异分析**：自动对比类型、可空、默认值差异
- **Dry-run 预览**：执行前先看前 N 条记录
- **SSE 实时进度**:服务端推送同步状态,速度/剩余时间实时显示
- **数据查询与导出**:写只读 SQL 直接查数据,一键把完整结果导出为 CSV(不限行数)
- **同步历史记录**:每次同步任务都存档,可查看详情和错误信息

## 技术栈

| 层级 | 技术 |
|------|------|
| 后端 | FastAPI + Pydantic + SQLite |
| 前端 | React 18 + Ant Design 5 + Vite + CodeMirror 6 |
| 数据库驱动 | PyMySQL / psycopg2-binary / pyodbc / cx_Oracle / sqlite3 |

## 目录结构

```
data-ferry/
├── start.sh                      # 一键启动脚本
├── backend/                      # FastAPI 后端
│   ├── main.py                   # 入口
│   ├── models.py                 # Pydantic 模型
│   ├── db/                       # SQLite 初始化
│   ├── adapters/                 # 数据库适配器（5 种数据库）
│   ├── routers/                  # API 路由
│   ├── services/                 # 业务服务层
│   └── requirements.txt
├── frontend/                     # React 前端
│   ├── package.json
│   ├── vite.config.js
│   └── src/
│       ├── api/                  # API 调用封装
│       ├── components/           # 组件
│       └── pages/                # 页面
└── README.md
```

## 启动方式

### 一键启动（macOS / Linux）

安装 Python 3、Node.js 和 npm 后，在项目根目录运行：

```bash
./start.sh           # 启动前后端，缺少依赖时自动安装
./start.sh --status  # 查看服务状态
./start.sh --stop    # 停止本项目启动的服务
```

打开 [数渡界面](http://127.0.0.1:3000) 或 [API 文档](http://127.0.0.1:8000/docs)。如果默认端口被占用，请先停止占用端口的程序再重试。已有服务请用 `./start.sh --restart` 重启，以应用本机监听设置。

### 手动启动后端

在项目根目录执行：

```bash
cd backend

# 创建虚拟环境（可选）
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate

# 安装依赖
pip install -r requirements.txt

# 启动服务（首次启动会自动创建 SQLite 数据库）
uvicorn main:app --reload --host 127.0.0.1 --port 8000
```

访问 http://127.0.0.1:8000/docs 查看 API 文档。

### 手动启动前端

另开一个终端，从项目根目录执行：

```bash
cd frontend

# 安装依赖
npm install

# 启动开发服务器
npm run dev
```

访问 http://127.0.0.1:3000 使用 Web 界面。

## 使用流程

1. **配置数据源**：在「数据源配置」页面添加你需要的数据源，选择对应的数据库类型和环境标签
2. **测试连接**：保存后可点击「测试连接」验证配置正确
3. **同步数据**：在「数据同步」页面选择源/目标数据源、表名、WHERE 条件
4. **分析差异**：点击「分析差异」查看字段差异和行数对比
5. **预览数据**:点击「预览数据」查看前 100 条记录
6. **执行同步**:确认无误后点击「开始同步」,通过 SSE 实时查看进度
7. **查看历史**:在「历史记录」页面查看所有同步任务
8. **查询与导出**:在「数据查询」页面选择数据源、写只读 SQL 查询,需要时点「导出 CSV」导出完整结果

## 支持的数据库

| 数据库 | 驱动 | 端口 | 备注 |
|--------|------|------|------|
| MySQL | PyMySQL | 3306 | 默认驱动 |
| PostgreSQL | psycopg2-binary | 5432 | 需要安装 |
| SQL Server | pyodbc | 1433 | 需要安装 |
| Oracle | cx_Oracle | 1521 | 需要安装（macOS 可能有问题）|
| SQLite | 内置 | - | db_name 填写文件路径 |

## 数据查询与导出

在「数据查询」页面选择一个数据源,写入 SQL 后点「查询」即可预览结果,点「导出 CSV」可把完整结果导出为文件。

- **SQL 编辑器**:语法高亮(按数据源类型切换 MySQL / ANSI 方言)、行号、括号自动闭合
- **表名 / 字段名补全**:选中数据源后自动拉取表与字段,输入表名会提示该表字段,输入 `表名.` 后提示对应字段
- 仅支持只读语句(`SELECT` / `WITH` / `SHOW` / `EXPLAIN` 等),写操作(INSERT/UPDATE/DELETE/DDL)与多语句会被拒绝
- 预览默认最多 200 行(可调整),导出则是**完整结果**,不受预览行数限制
- 导出为 UTF-8(BOM)CSV,Excel 可直接打开;NULL 输出为空,二进制字段按 base64 输出
- MySQL / PostgreSQL 使用服务端流式游标,导出时分批读库、分批写盘,内存占用恒定,可导出超大表

快捷键:`Ctrl/Cmd + Enter` 执行查询,`Ctrl/Cmd + Space` 手动触发补全。

对应接口:`POST /api/query`(预览)、`POST /api/query/export`(导出 CSV)、`GET /api/connections/{id}/tables/{table}/columns`(编辑器补全用的字段列表)。

## 注意事项

- 数据源密码使用 base64 简单混淆(内网工具够用)
- 「数据查询」的导出会先把结果写入系统临时文件,下载完成后自动清理
- 前后端默认仅监听本机 `127.0.0.1`，端口分别为 8000 和 3000
- 前端通过 Vite 代理转发 `/api` 到后端
- 跨数据库类型同步（如 MySQL → PostgreSQL）会显示类型兼容性提示

## 开发

#### 添加新数据库类型

1. 在 `backend/adapters/` 创建新适配器（如 `xxx_adapter.py`），继承 `BaseAdapter`
2. 在 `backend/adapters/__init__.py` 的 `ADAPTERS` 字典注册
3. 在 `backend/services/table_service.py` 的 `TYPE_MAPPING_NOTES` 添加跨数据库类型说明
4. 在前端的 `DbTypeTag.jsx` 和 `ConnectionForm.jsx` 添加对应的 UI

## License

Internal use only.