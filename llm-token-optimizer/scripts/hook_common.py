"""What the parts of the hook share: its settings and its folder."""
import os


def limit(name, default):
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


CACHE = os.path.join(os.path.expanduser("~"), ".cache", "llm-token-optimizer")


def private_dir(path):
    os.makedirs(CACHE, mode=0o700, exist_ok=True)
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path
