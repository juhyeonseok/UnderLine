#!/usr/bin/env python
"""Django 관리 명령의 진입점.

    python manage.py migrate        # 처음 한 번: DB 만들기
    python manage.py runserver      # 웹 화면 열기 (http://127.0.0.1:8000)
    python manage.py process a.pdf  # 화면 없이 PDF 한 개 처리
"""
import os
import sys


def main():
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")
    from django.core.management import execute_from_command_line
    execute_from_command_line(sys.argv)


if __name__ == "__main__":
    main()
