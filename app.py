import sys
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QMainWindow, QWidget, QVBoxLayout, QLabel, QTabWidget, QMessageBox
from PySide6.QtGui import QFont
from settings import build_connection_string
from db import DatabaseManager
from kanban import KanbanBoard
from products import ProductListWidget
from bom import BOMWidget
from inventory import InventoryWidget

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.db: DatabaseManager | None = None
        self._ui(); self._connect_db(); self._tabs()

    def _ui(self):
        self.setWindowTitle("NAI n' MUSE Fashion Management System")
        self.showMaximized()
        cw = QWidget(); self.setCentralWidget(cw)
        lay = QVBoxLayout(cw)
        hdr = QLabel("NAI n' MUSE Fashion Management System")
        hdr.setFont(QFont("Arial", 18, QFont.Bold))
        hdr.setStyleSheet("QLabel{background:qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #4CAF50, stop:1 #2196F3);color:white;padding:15px;border-radius:8px;margin:5px}")
        hdr.setAlignment(Qt.AlignCenter)
        lay.addWidget(hdr)
        self.tabs = QTabWidget(); self.tabs.setStyleSheet("QTabBar::tab:selected{background:#4CAF50;color:white;font-weight:bold}")
        lay.addWidget(self.tabs)
        self.statusBar().showMessage("Sẵn sàng")

    def _connect_db(self):
        try:
            cs = build_connection_string()
            import pyodbc
            cn = pyodbc.connect(cs); cn.close()
            self.db = DatabaseManager(cs)
            self.statusBar().showMessage("Đã kết nối cơ sở dữ liệu")
        except Exception as e:
            QMessageBox.critical(self, "Lỗi", f"Kết nối CSDL thất bại: {e}")
            sys.exit(1)

    def _tabs(self):
        if not self.db:
            return
        self.tabs.addTab(KanbanBoard(self.db), "📋 Kanban")
        self.tabs.addTab(ProductListWidget(self.db), "📦 Sản phẩm")
        self.tabs.addTab(BOMWidget(self.db), "🔧 BOM & Định mức")
        self.tabs.addTab(InventoryWidget(self.db), "📊 Tồn kho")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    w = MainWindow(); w.show()
    sys.exit(app.exec())