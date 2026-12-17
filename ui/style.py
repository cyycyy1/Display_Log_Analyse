"""主窗口的浅色桌面主题。"""

WINDOW_STYLE = """
QMainWindow, QSplitter::handle { background: #F3F4F7; }
QWidget { font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif; color: #1D1D1F; font-size: 13px; }
QFrame#panel { background: white; border-radius: 13px; border: 1px solid #DFE2E8; }
QLabel#title { font-size: 21px; font-weight: 600; }
QLabel#heading { font-size: 15px; font-weight: 600; }
QLabel#hostCaption { color: #626773; }
QLabel#secondary { color: #626773; font-size: 12px; }
QLineEdit, QComboBox, QDateTimeEdit, QPushButton {
    background: white; border: 1px solid #D1D5DC; border-radius: 7px;
    min-height: 30px; padding: 0 9px;
}

QPushButton, QComboBox { font-weight: 400; padding: 0 15px; }
QPushButton::menu-indicator { subcontrol-position: right center; right: 5px; }
QPushButton:hover, QComboBox:hover, QDateTimeEdit:hover { background: #F1F6FE; border-color: #99BEEA; }
QPushButton:pressed, QComboBox:on { background: #DFEBFC; }
QPushButton#primary { background: #0071E3; color: white; border-color: #0071E3; }
QPushButton#primary:hover { background: #007AF4; }
QPushButton#primary:pressed { background: #005EBE; }
QPushButton#trace:enabled { background: #E6F1FF; color: #0062C5; border-color: #C5DEFA; }
QPushButton#trace:hover { background: #D1E7FF; }
QPushButton#trace:pressed { background: #BBD9FD; }
QLineEdit:focus, QDateTimeEdit:focus, QComboBox:focus, QPushButton:focus { border: 1px solid #2589F7; }
QPushButton:disabled, QComboBox:disabled, QDateTimeEdit:disabled, QLineEdit:disabled {
    background: #F6F7F9; color: #828691; border-color: #E3E5EA;
}
QTableWidget {
    border: none; background: white; alternate-background-color: #F7F8FA;
    selection-background-color: #DCEBFF; selection-color: #123663;
}
QTableWidget::item { padding: 3px 10px; }
QHeaderView::section { color: #555B66; background: #EFF1F5; border: 0; padding: 6px 10px; font-weight: 600; }
QProgressBar { border: none; background: #E4E7EC; border-radius: 3px; }
QProgressBar::chunk { background: #087DF1; border-radius: 3px; }
QComboBox::drop-down { width: 22px; border: none; }
QComboBox QAbstractItemView { outline: none; }
QComboBox QAbstractItemView::item { background-color: white; border-radius: 4px; padding: 6px 13px; }
QMenu::item { padding: 6px 16px; }
QComboBox QAbstractItemView::item:selected, QMenu::item:selected {
    background: #0071E3; color: white; border-radius: 4px;
}
QComboBox QAbstractItemView, QMenu { background: white; border: 1px solid #D8DBE2; padding: 4px; }
"""
