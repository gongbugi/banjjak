"""앱 VM의 백업 SAS를 새로 발급해 갈고, 그 SAS로 백업을 한 번 돌려 확인한다. 본인이 PC에서 돌린다 (만료 전 한 해 한 번).

사용 (레포 루트, PowerShell): app\\.venv\\Scripts\\python deploy\\backup_sas.py
- az login이 돼 있어야 한다. 2 ~ 4분 걸린다. 묻는 것은 없다
- 권한은 만들기 · 쓰기만 (읽기 · 목록 · 지우기 없음). 서버가 털려도 기존 백업을 못 지운다
- 저장 계정 키와 SAS는 화면 · 명령 인자 · 파일에 안 남는다. VM에는 vm_secret.py와 같은 길로 간다
- 옛 SAS는 스스로 만료될 때까지 살아 있다. 그 전에 끊으려면 저장 계정 키를 돌린다
"""
import os
import shutil
import subprocess
from datetime import date, timedelta

from grafana_cloud import put_secret, vm_run

GROUP, PREFIX, CONTAINER = "rg-banjjak", "banjjakbk", "pg-backups"   # infra/azure/create-backup.ps1이 만든 것
DAYS = 365   # 놓치면 백업이 실패하고 Better Stack 하트비트가 끊겨 안다


def az(*args, **env):
    r = subprocess.run([shutil.which("az"), *args, "-o", "tsv"], capture_output=True, text=True, env={**os.environ, **env})
    if r.returncode:
        raise SystemExit(f"az {' '.join(args[:3])} 실패: {r.stderr.strip()[:300]}")
    return r.stdout.strip()


def new_sas(account, key, expiry):
    sas = az("storage", "container", "generate-sas", "-n", CONTAINER, "--permissions", "cw", "--expiry", expiry, "--https-only",
             AZURE_STORAGE_ACCOUNT=account, AZURE_STORAGE_KEY=key)
    # 10-21에 az가 실패했는데 빈 SAS가 그대로 들어간 적이 있다. 모양이 다르면 VM을 건드리지 않는다
    if not all(part in f"&{sas}" for part in ("&se=", "&sp=cw&", "&spr=https&", "&sig=")) or len(sas.split()) != 1:
        raise SystemExit("발급된 SAS 모양이 다르다. VM은 그대로다")
    return sas


def backup_once():
    # 실패해도 0으로 끝내고 로그로 판단한다: vm_run은 실패하면 출력을 버린다
    out = vm_run("s=$(date '+%F %T'); systemctl start banjjak-backup.service; "
                 "journalctl -u banjjak-backup.service --since \"$s\" --no-pager -o cat | "
                 "grep -E '^(dumped|uploaded|heartbeat|no backup|curl:|pg_dump:)|Failed' || true")
    print(out.strip())
    if "\nuploaded " not in f"\n{out}":
        raise SystemExit("백업 올리기가 확인되지 않았다. 새 SAS는 VM에 들어가 있다")


def main():
    accounts = [a for a in az("storage", "account", "list", "-g", GROUP, "--query", "[].name").split() if a.startswith(PREFIX)]
    if len(accounts) != 1:
        raise SystemExit(f"{GROUP}에서 {PREFIX}로 시작하는 저장 계정이 하나가 아니다: {accounts}")
    expiry = f"{date.today() + timedelta(DAYS)}T00:00Z"
    key = az("storage", "account", "keys", "list", "-g", GROUP, "-n", accounts[0], "--query", "[0].value")
    put_secret("backup-blob-sas", new_sas(accounts[0], key, expiry))
    print(f"새 SAS를 넣었다 (만료 {expiry}). 백업을 한 번 돌린다")
    backup_once()


if __name__ == "__main__":
    main()
