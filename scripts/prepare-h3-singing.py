#!/usr/bin/env python3
"""兼容入口：已更名为 prepare-h3-performance.py，参数与输出完全相同。"""

import runpy
from pathlib import Path

if __name__ == '__main__':
    runpy.run_path(str(Path(__file__).with_name('prepare-h3-performance.py')), run_name='__main__')
