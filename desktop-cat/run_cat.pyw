"""Запуск без консольного окна: двойной клик или pythonw run_cat.pyw."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from ryzhik.app import main  # noqa: E402

sys.exit(main())
