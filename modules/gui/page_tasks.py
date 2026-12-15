"""Let native pages use an asynchronous desktop action when one is available."""
from functools import partial

from PySide6 import QtCore, QtWidgets
from shiboken6 import isValid


def run_page_task(page, action, finished, *args, **kwargs):
    submit = getattr(action, "submit", None) if isinstance(action, partial) else None
    if submit is None:
        finished(action(*args, **kwargs))
        return

    # Only this page is busy. The tray, chat and other settings remain usable.
    page.setEnabled(False)
    progress = QtWidgets.QProgressDialog("正在处理，请稍候…", "", 0, 0, page)
    progress.setWindowModality(QtCore.Qt.WindowModality.NonModal)
    progress.setCancelButton(None)
    progress.setMinimumDuration(350)
    progress.setValue(0)

    def deliver(future):
        if not isValid(page) or not isValid(progress):
            return
        page.setEnabled(True)
        progress.close()
        progress.deleteLater()
        try:
            result = future.result(timeout=0)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(page, "操作未完成", str(exc))
            return
        finished(result)

    # Leave the socket callback before opening dialogs or making another request.
    job = submit(*args, **kwargs)
    job.add_done_callback(lambda f: QtCore.QTimer.singleShot(0, lambda: deliver(f)))
