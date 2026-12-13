"""Запуск Smart Maze на Mac и Windows из терминала в отдельном окружении."""
import os
from pathlib import Path
import subprocess
import sys


def main():
    if sys.version_info < (3, 9):
        print('Нужен Python 3.9 или новее. Рекомендуется Python 3.12.', file=sys.stderr)
        return 1
    root = Path(__file__).resolve().parent
    environment = root / ('.venv-windows' if sys.platform == 'win32' else '.venv-macos')
    python = environment / ('Scripts/python.exe' if sys.platform == 'win32' else 'bin/python')
    os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')
    try:
        if not python.is_file():
            print('Создание окружения игры…', flush=True)
            subprocess.run([sys.executable, '-m', 'venv', str(environment)], check=True)
        probe = subprocess.run([str(python), '-c',
                                'import pygame; assert pygame.version.ver == "2.6.1"'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if probe.returncode:
            print('Установка pygame. При первом запуске нужен интернет…', flush=True)
            subprocess.run([str(python), '-m', 'pip', 'install', '-r', str(root / 'requirements.txt')], check=True)
        return subprocess.call([str(python), str(root / 'main.py'), *sys.argv[1:]], cwd=str(root))
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f'Не удалось запустить игру: {exc}', file=sys.stderr)
        print('Проверьте установку Python, доступ к интернету и права записи в папку игры.', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        return 130


if __name__ == '__main__':
    raise SystemExit(main())
