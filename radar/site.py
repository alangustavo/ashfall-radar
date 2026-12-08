"""Publish the dashboard to this repo's gh-pages branch (GitHub Pages), rewritten as one commit each time.

Enabled when RADAR_PAGES_REPO is set (e.g. git@github.com:owner/ashfall-radar.git). Auth: an SSH deploy key
with write access to this repo only (RADAR_PAGES_KEY, default ~/.ssh/radar_deploy).
"""
import logging
import os
import subprocess
import tempfile
from pathlib import Path

from . import report

log = logging.getLogger('radar')


def publish(data_dir=None):
    repo = os.getenv('RADAR_PAGES_REPO')
    if not repo:
        return False
    key = os.path.expanduser(os.getenv('RADAR_PAGES_KEY', '~/.ssh/radar_deploy'))
    env = dict(os.environ, GIT_SSH_COMMAND=f'ssh -i {key} -o IdentitiesOnly=yes -o BatchMode=yes')
    who = ['-c', 'user.name=radar-bot', '-c', 'user.email=radar-bot@users.noreply.github.com']
    with tempfile.TemporaryDirectory() as tmp:
        report.build(data_dir, tmp)
        Path(tmp, '.nojekyll').touch()
        if os.getenv('RADAR_PAGES_CNAME'):              # custom domain (GitHub Pages keeps it only if the branch has it)
            Path(tmp, 'CNAME').write_text(os.getenv('RADAR_PAGES_CNAME').strip() + chr(10), encoding='utf-8')

        def git(*args):
            subprocess.run(['git', *args], cwd=tmp, env=env, check=True, capture_output=True, timeout=120)

        git('init', '-q', '-b', 'gh-pages')
        git(*who, 'add', '-A')
        git(*who, 'commit', '-q', '-m', 'dashboard update')
        git('push', '-q', '--force', repo, 'gh-pages')
    log.info('dashboard published to gh-pages')
    return True
