"""Manual rules-question desktop overlay for practice beside RiftAtlas.

Run with: uv run --group desktop python src/overlay.py
"""

import sys
import time
import os

import requests

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QStyle,
    QSystemTrayIcon,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from rag_chain import MAX_QUESTION_CHARS, build_chain


class QueryWorker(QThread):
    """Run hosted retrieval and generation outside the UI thread."""

    answered = Signal(object)
    failed = Signal(str)

    def __init__(self, question: str, history: list[dict], parent=None) -> None:
        super().__init__(parent)
        self.question = question
        self.history = history

    def run(self) -> None:
        try:
            endpoint = os.environ.get("RIFTPAL_API_URL")
            if endpoint:
                token = os.environ.get("RIFTPAL_API_TOKEN")
                response = requests.post(
                    endpoint.rstrip("/") + "/ask",
                    json={"question": self.question, "history": self.history},
                    headers={"Authorization": f"Bearer {token}"} if token else None,
                    timeout=120,
                )
                response.raise_for_status()
                result = response.json()
            else:
                result = build_chain()(self.question, history=self.history)
        except Exception as exc:
            self.failed.emit(f"Rules query failed: {type(exc).__name__}: {exc}")
        else:
            self.answered.emit(result)


class OverlayWindow(QWidget):
    """Always-on-top manual query window with tray-based show and hide."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("RiftPal Rules")
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.resize(460, 520)
        self.messages: list[dict] = []
        self.query_times: list[float] = []
        self.worker: QueryWorker | None = None
        self.pending_question: str | None = None

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Ask a Riftbound rules question"))
        row = QHBoxLayout()
        self.question = QLineEdit()
        self.question.setPlaceholderText("Type a ruling question…")
        self.question.setMaxLength(MAX_QUESTION_CHARS)
        self.question.returnPressed.connect(self.ask)
        row.addWidget(self.question)
        self.ask_button = QPushButton("Ask")
        self.ask_button.clicked.connect(self.ask)
        row.addWidget(self.ask_button)
        layout.addLayout(row)

        layout.addWidget(QLabel("Answer"))
        self.answer = QTextBrowser()
        self.answer.setOpenExternalLinks(False)
        layout.addWidget(self.answer, 2)
        layout.addWidget(QLabel("Sources"))
        self.sources = QTextBrowser()
        self.sources.setOpenExternalLinks(False)
        layout.addWidget(self.sources, 1)

        controls = QHBoxLayout()
        self.hide_button = QPushButton("Hide")
        self.hide_button.clicked.connect(self.hide_overlay)
        controls.addWidget(self.hide_button)
        close_button = QPushButton("Close")
        close_button.clicked.connect(QApplication.instance().quit)
        controls.addWidget(close_button)
        layout.addLayout(controls)

        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            menu = QMenu(self)
            menu.addAction("Show RiftPal", self.show_overlay)
            menu.addAction("Hide RiftPal", self.hide_overlay)
            menu.addSeparator()
            menu.addAction("Close RiftPal", QApplication.instance().quit)
            self.tray = QSystemTrayIcon(self)
            self.tray.setIcon(
                QApplication.style().standardIcon(QStyle.StandardPixmap.SP_DialogHelpButton)
            )
            self.tray.setToolTip("RiftPal Rules")
            self.tray.setContextMenu(menu)
            self.tray.activated.connect(lambda _reason: self.show_overlay())
            self.tray.show()

    def show_overlay(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def hide_overlay(self) -> None:
        if self.tray:
            self.hide()
        else:
            self.showMinimized()

    def ask(self) -> None:
        question = self.question.text().strip()
        if not question or self.worker is not None:
            return
        now = time.monotonic()
        self.query_times = [at for at in self.query_times if now - at < 60]
        if len(self.query_times) >= 3:
            self.answer.setPlainText("Please wait a minute before asking another question.")
            return
        self.query_times.append(now)
        history = self.messages[-6:]
        self.pending_question = question
        self.answer.setPlainText("Consulting the rules…")
        self.sources.clear()
        self.question.setEnabled(False)
        self.ask_button.setEnabled(False)
        self.worker = QueryWorker(question, history, self)
        self.worker.answered.connect(self.show_result)
        self.worker.failed.connect(self.show_error)
        self.worker.finished.connect(self.finish_query)
        self.worker.start()

    def show_result(self, result: dict) -> None:
        self.answer.setPlainText(result["answer"])
        self.messages.append({"role": "user", "content": self.pending_question})
        self.messages.append({"role": "assistant", "content": result["answer"]})
        lines = []
        for doc in result["sources"]:
            meta = doc.metadata if hasattr(doc, "metadata") else doc["metadata"]
            label = meta.get("rule_number") or meta.get("section_title") or meta["source"]
            excerpt = doc.page_content[:500] if hasattr(doc, "page_content") else doc["text"]
            lines.append(f"[{meta['source']}] {label}\n{excerpt}")
        self.sources.setPlainText("\n\n".join(lines))

    def show_error(self, message: str) -> None:
        self.answer.setPlainText(message)

    def finish_query(self) -> None:
        self.pending_question = None
        self.question.setEnabled(True)
        self.ask_button.setEnabled(True)
        self.question.clear()
        self.question.setFocus()
        if self.worker:
            self.worker.deleteLater()
            self.worker = None


def main() -> None:
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(True)
    window = OverlayWindow()
    window.show_overlay()
    raise SystemExit(app.exec())


if __name__ == "__main__":
    main()
