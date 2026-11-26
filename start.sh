#!/bin/bash
# ETL Web 一键启动脚本
# 用法: ./start.sh [选项]
#   --only-backend    仅启动后端
#   --only-frontend   仅启动前端
#   --stop            停止所有服务
#   --restart         重启所有服务
#   --status          查看服务状态
#   --import-config   从 config.py 导入配置

set -e

# 颜色定义
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
PURPLE='\033[0;35m'
CYAN='\033[0;36m'
NC='\033[0m'

# 路径配置
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
BACKEND_DIR="$PROJECT_ROOT/backend"
FRONTEND_DIR="$PROJECT_ROOT/frontend"

# 兼容 IDE 提供的精简 PATH，同时保留用户配置的运行时优先级。
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin"

# 本机监听地址与端口配置
LOCAL_HOST=127.0.0.1
BACKEND_PORT=8000
FRONTEND_PORT=3000

# 日志目录
LOG_DIR="$PROJECT_ROOT/logs"
mkdir -p "$LOG_DIR"
BACKEND_LOG="$LOG_DIR/backend.log"
FRONTEND_LOG="$LOG_DIR/frontend.log"

# PID 文件
BACKEND_PID_FILE="$LOG_DIR/backend.pid"
FRONTEND_PID_FILE="$LOG_DIR/frontend.pid"
BACKEND_COMMAND=' -m uvicorn main:app '
FRONTEND_COMMAND='/node_modules/.bin/vite '

# 打印信息函数
print_info()    { echo -e "${BLUE}[INFO]${NC} $1"; }
print_success() { echo -e "${GREEN}[✓]${NC} $1"; }
print_warn()    { echo -e "${YELLOW}[!]${NC} $1"; }
print_error()   { echo -e "${RED}[✗]${NC} $1"; }
print_step()    { echo -e "\n${PURPLE}==== $1 ====${NC}"; }

require_command() {
    if ! command -v "$1" >/dev/null 2>&1; then
        print_error "找不到命令 $1，请安装后重试" >&2
        return 1
    fi
}

# 只检查 TCP 监听端口；提供 PID 时，验证该进程自身已在监听。
check_port() {
    local port=$1 pid=${2:-}
    if [ -n "$pid" ]; then
        lsof -a -p "$pid" -tiTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1
    else
        lsof -tiTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1
    fi
}

# PID 文件可能来自旧项目或已过期，工作目录和启动命令都必须匹配。
process_running() {
    local pid_file=$1 dir=$2 signature=$3 pid args
    [ -f "$pid_file" ] || return 1
    IFS= read -r pid < "$pid_file" || return 1
    [[ "$pid" =~ ^[1-9][0-9]*$ && "$pid" != 1 ]] || return 1
    args=$(ps -p "$pid" -o command= 2>/dev/null) || return 1
    [[ "$args" == *"$signature"* ]] || return 1
    lsof -a -p "$pid" -d cwd -t "$dir" >/dev/null 2>&1 || return 1
    printf '%s\n' "$pid"
}

stop_service() {
    local name=$1 pid_file=$2 dir=$3 signature=$4 pid retry
    if pid=$(process_running "$pid_file" "$dir" "$signature"); then
        print_info "停止${name}服务 (PID: $pid)..."
        kill "$pid" 2>/dev/null || true
        for ((retry=0; retry<20; retry++)); do
            if ! process_running "$pid_file" "$dir" "$signature" >/dev/null; then
                rm -f "$pid_file"
                print_success "${name}已停止"
                return 0
            fi
            sleep 0.25
        done
        print_error "${name}进程 $pid 未退出" >&2
        return 1
    fi
    rm -f "$pid_file"
}

stop_backend() {
    stop_service 后端 "$BACKEND_PID_FILE" "$BACKEND_DIR" "$BACKEND_COMMAND"
}

stop_frontend() {
    stop_service 前端 "$FRONTEND_PID_FILE" "$FRONTEND_DIR" "$FRONTEND_COMMAND"
}

select_python() {
    if [ -z "${PYTHON_BIN:-}" ]; then
        if [ -x "$BACKEND_DIR/.venv/bin/python" ]; then
            PYTHON_BIN="$BACKEND_DIR/.venv/bin/python"
        elif [ -x "$PROJECT_ROOT/.venv/bin/python" ]; then
            PYTHON_BIN="$PROJECT_ROOT/.venv/bin/python"
        elif [ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ]; then
            PYTHON_BIN="$VIRTUAL_ENV/bin/python"
        else
            PYTHON_BIN=python3
        fi
    fi
    require_command "$PYTHON_BIN"
}

# 安装后端依赖
install_backend_deps() {
    print_step "检查后端依赖"
    local explicit_python=${PYTHON_BIN:-}
    select_python

    if "$PYTHON_BIN" -c 'import fastapi, uvicorn, aiosqlite, pymysql; from pydantic import TypeAdapter' 2>/dev/null; then
        print_success "后端依赖已存在"
        return 0
    fi

    if [ -z "$explicit_python" ] && [ -z "${PIP_BIN:-}" ] && [ "$PYTHON_BIN" = python3 ]; then
        print_info "创建虚拟环境 (backend/.venv)..."
        "$PYTHON_BIN" -m venv "$BACKEND_DIR/.venv"
        PYTHON_BIN="$BACKEND_DIR/.venv/bin/python"
    fi
    print_info "安装后端依赖..."
    if [ -n "${PIP_BIN:-}" ]; then
        "$PIP_BIN" install -r "$BACKEND_DIR/requirements.txt"
    else
        "$PYTHON_BIN" -m pip install -r "$BACKEND_DIR/requirements.txt"
    fi
    print_success "后端依赖安装完成"
}

# 安装前端依赖
install_frontend_deps() {
    print_step "检查前端依赖"
    require_command node
    if [ ! -x "$FRONTEND_DIR/node_modules/.bin/vite" ]; then
        require_command npm
        print_info "安装前端依赖（首次启动需要一些时间）..."
        (cd "$FRONTEND_DIR" && npm install)
        print_success "前端依赖安装完成"
    else
        print_success "前端依赖已存在"
    fi
}

# 导入配置
import_config() {
    print_step "从 config.py 导入配置"
    local config_path="$PROJECT_ROOT/config.py"
    if [ ! -f "$config_path" ]; then
        config_path="$(dirname "$PROJECT_ROOT")/config.py"
    fi
    if [ ! -f "$config_path" ]; then
        print_warn "config.py 不存在，跳过导入"
        return 0
    fi

    select_python
    "$PYTHON_BIN" "$BACKEND_DIR/import_from_config.py" "$config_path"
}

ensure_port_free() {
    if check_port "$1"; then
        print_error "端口 $1 已被占用，请先停止占用该端口的程序再重试。" >&2
        return 1
    fi
}

wait_for_service() {
    local pid=$1 port=$2 path=$3 retry
    for ((retry=0; retry<30; retry++)); do
        kill -0 "$pid" 2>/dev/null || return 1
        if check_port "$port" "$pid" && curl -fsS --noproxy '*' --max-time 1 \
            "http://$LOCAL_HOST:$port$path" >/dev/null 2>&1; then
            return 0
        fi
        sleep 0.5
    done
    return 1
}

# 启动后端
start_backend() {
    print_step "启动后端服务 (端口 $BACKEND_PORT)"
    if process_running "$BACKEND_PID_FILE" "$BACKEND_DIR" "$BACKEND_COMMAND" >/dev/null; then
        print_info "后端已在运行: http://$LOCAL_HOST:$BACKEND_PORT"
        return 0
    fi
    ensure_port_free "$BACKEND_PORT"
    require_command curl
    install_backend_deps

    (cd "$BACKEND_DIR" && exec nohup "$PYTHON_BIN" -m uvicorn main:app --host "$LOCAL_HOST" --port "$BACKEND_PORT") \
        </dev/null > "$BACKEND_LOG" 2>&1 &
    local pid=$!
    printf '%s\n' "$pid" > "$BACKEND_PID_FILE"

    if wait_for_service "$pid" "$BACKEND_PORT" /health; then
        print_success "后端已启动: http://$LOCAL_HOST:$BACKEND_PORT"
        print_info "API 文档: http://$LOCAL_HOST:$BACKEND_PORT/docs"
        return 0
    fi
    print_error "后端启动失败，查看日志: $BACKEND_LOG" >&2
    stop_backend || true
    return 1
}

# 启动前端
start_frontend() {
    print_step "启动前端服务 (端口 $FRONTEND_PORT)"
    if process_running "$FRONTEND_PID_FILE" "$FRONTEND_DIR" "$FRONTEND_COMMAND" >/dev/null; then
        print_info "前端已在运行: http://$LOCAL_HOST:$FRONTEND_PORT"
        return 0
    fi
    ensure_port_free "$FRONTEND_PORT"
    require_command curl
    install_frontend_deps

    # 直接跟踪 Vite 的 PID，停止时不会留下 npm 派生的监听进程。
    (cd "$FRONTEND_DIR" && exec nohup node ./node_modules/.bin/vite --host "$LOCAL_HOST" --port "$FRONTEND_PORT" --strictPort) \
        </dev/null > "$FRONTEND_LOG" 2>&1 &
    local pid=$!
    printf '%s\n' "$pid" > "$FRONTEND_PID_FILE"

    if wait_for_service "$pid" "$FRONTEND_PORT" /; then
        print_success "前端已启动: http://$LOCAL_HOST:$FRONTEND_PORT"
        return 0
    fi
    print_error "前端启动失败，查看日志: $FRONTEND_LOG" >&2
    stop_frontend || true
    return 1
}

# 打开浏览器
open_browser() {
    local url="http://$LOCAL_HOST:$FRONTEND_PORT"
    if command -v open >/dev/null 2>&1; then
        # macOS
        open "$url" 2>/dev/null || true
    elif command -v xdg-open >/dev/null 2>&1; then
        # Linux
        xdg-open "$url" 2>/dev/null || true
    fi
}

# 查看服务状态
show_status() {
    print_step "服务状态"

    local pid
    echo ""
    echo -e "${CYAN}后端服务:${NC}"
    if pid=$(process_running "$BACKEND_PID_FILE" "$BACKEND_DIR" "$BACKEND_COMMAND"); then
        echo -e "  状态: ${GREEN}运行中${NC} (PID: $pid)"
        echo "  地址: http://$LOCAL_HOST:$BACKEND_PORT"
        echo "  日志: $BACKEND_LOG"
    else
        echo -e "  状态: ${RED}未运行${NC}"
    fi

    echo ""
    echo -e "${CYAN}前端服务:${NC}"
    if pid=$(process_running "$FRONTEND_PID_FILE" "$FRONTEND_DIR" "$FRONTEND_COMMAND"); then
        echo -e "  状态: ${GREEN}运行中${NC} (PID: $pid)"
        echo "  地址: http://$LOCAL_HOST:$FRONTEND_PORT"
        echo "  日志: $FRONTEND_LOG"
    else
        echo -e "  状态: ${RED}未运行${NC}"
    fi
}

# 显示帮助
show_help() {
    cat << EOF
${GREEN}ETL Web 一键启动脚本${NC}

用法: $0 [选项]

选项:
    (无参数)         启动后端 + 前端（默认）
    --only-backend   仅启动后端
    --only-frontend  仅启动前端
    --stop           停止所有服务
    --restart        重启所有服务
    --status         查看服务状态
    --import-config  从 config.py 导入配置到数据库
    --help, -h       显示帮助

示例:
    $0                    # 启动所有服务
    $0 --restart          # 重启所有服务
    $0 --stop             # 停止所有服务
    $0 --only-backend     # 只启动后端
    $0 --import-config    # 导入配置

端口:
    后端: $BACKEND_PORT
    前端: $FRONTEND_PORT

日志目录: $LOG_DIR
EOF
}

# 主函数
main() {
    echo -e "${GREEN}"
    echo "╔════════════════════════════════════════╗"
    echo "║       ETL Web 一键启动脚本 v1.0        ║"
    echo "╚════════════════════════════════════════╝"
    echo -e "${NC}"

    case "${1:-}" in
        ""|--stop|--restart|--status|--only-backend|--only-frontend) require_command lsof ;;
    esac

    case "${1:-}" in
        --stop)
            stop_backend
            stop_frontend
            print_success "所有服务已停止"
            exit 0
            ;;
        --restart)
            stop_backend
            stop_frontend
            sleep 1
            start_backend
            start_frontend
            show_status
            open_browser
            exit 0
            ;;
        --status)
            show_status
            exit 0
            ;;
        --help|-h)
            show_help
            exit 0
            ;;
        --import-config)
            import_config
            exit 0
            ;;
        --only-backend)
            start_backend
            show_status
            exit 0
            ;;
        --only-frontend)
            start_frontend
            show_status
            open_browser
            exit 0
            ;;
        "")
            # 默认启动所有服务
            start_backend
            start_frontend
            show_status
            open_browser

            echo ""
            print_step "完成"
            echo -e "${CYAN}访问地址:${NC}"
            echo "  前端界面: http://$LOCAL_HOST:$FRONTEND_PORT"
            echo "  后端 API: http://$LOCAL_HOST:$BACKEND_PORT"
            echo "  API 文档: http://$LOCAL_HOST:$BACKEND_PORT/docs"
            echo ""
            print_info "日志目录: $LOG_DIR"
            print_info "停止服务: $0 --stop"
            echo ""
            ;;
        *)
            print_error "未知参数: $1"
            show_help
            exit 1
            ;;
    esac
}

main "$@"
