import os
import random
import secrets
import sqlite3
import time
import json
import subprocess
import atexit
import sys
from pathlib import Path
import threading
import hmac
from PIL import Image
from contextlib import contextmanager
  
from decimal import Decimal, InvalidOperation
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode, urlparse

import requests
from pywebpush import webpush, WebPushException
import psycopg2
import psycopg2.extras
# Always resolve the canonical root-level failover manager before the backend shim.\nREPO_ROOT = Path(__file__).resolve().parents[1]\nif str(REPO_ROOT) not in sys.path:\n    sys.path.insert(0, str(REPO_ROOT))\n\nfrom database_manager import check_primary, get_connection as managed_database_connection, status as database_failover_status
from psycopg2.pool import ThreadedConnectionPool

from flask import (
    Flask,
    redirect,
    session,
    request,
    jsonify,
    render_template,
    make_response,
    send_from_directory,
    g