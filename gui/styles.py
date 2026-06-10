"""
样式常量定义
集中管理所有样式相关的常量和 QSS
"""

# 颜色常量
class Colors:
    PRIMARY = "#0078D4"          # Fluent Blue
    SUCCESS = "#10B981"          # 成功绿
    WARNING = "#F59E0B"          # 警告黄
    ERROR = "#EF4444"            # 错误红
    GRAY = "#6B7280"             # 灰色文本
    LIGHT_GRAY = "#9CA3AF"       # 浅灰色
    TEXT_PRIMARY = "#374151"     # 主文本色
    
    # 状态颜色
    STATUS_CONNECTED = "#10B981"
    STATUS_DISCONNECTED = "#EF4444"
    STATUS_MONITORING = "#10B981"
    STATUS_STOPPED = "#9CA3AF"

# QSS 样式表
class QSS:
    # 滚动区域样式
    SCROLL_AREA = """
        QScrollArea {
            border: none;
            background: transparent;
        }
    """
    
    # 副标题样式
    SUBTITLE = f"""
        color: {Colors.GRAY};
        margin-bottom: 4px;
    """
    
    # 进度标签样式
    PROGRESS_LABEL = f"""
        color: {Colors.GRAY};
    """
    
    PROGRESS_PERCENT = f"""
        color: {Colors.PRIMARY};
        font-weight: bold;
    """
    
    PROGRESS_FILE = f"""
        color: {Colors.LIGHT_GRAY};
    """
    
    # 状态指示器样式
    def status_dot(color: str) -> str:
        return f"color: {color}; font-size: 12px;"
    
    def status_text(color: str = Colors.GRAY) -> str:
        return f"color: {color};"
    
    # 卡片标题样式
    CARD_TITLE = f"""
        color: {Colors.GRAY};
    """
    
    # 卡片值样式
    def card_value(color: str = Colors.PRIMARY) -> str:
        return f"color: {color}; font-weight: 700;"
