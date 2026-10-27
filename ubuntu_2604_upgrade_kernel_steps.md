---
name: ubuntu-2604-upgrade-kernel-steps
description: Remaining steps to update kernel to latest and do-release-upgrade 24.04→26.04
metadata: 
  node_type: memory
  type: project
  originSessionId: 1f27b977-f8b7-4b6d-a786-88df90af800b
  modified: 2026-09-25T07:04:19.558Z
---

24.04 (noble) を 26.04 にアップグレードする前段階として、カーネルを最新化する作業の続き。[[pc_sleep_resume_freeze]] の再発リスクに注意しながら進める。

**済み (2026-09-25):**
- `sudo apt-mark unhold linux-image-generic-hwe-24.04 linux-headers-generic-hwe-24.04`
- `sudo apt update && sudo apt full-upgrade` → HWE メタが 7.0.0-30 → 7.0.0-34 に更新される見込み（旧 `linux-image-7.0.0-30-generic` はそのまま残る）
- 直前の状態: 起動中カーネルは 6.17.0-40-generic（hold 済み、退避用に温存）。7.0.0 系は過去にサスペンド/復帰フリーズを起こしたリビジョンあり（7.0.0-28 で発生、6.17.0-40 で解消）。

**次にやること（再起動後）:**

1. 再起動して新カーネル（7.0.0-34-generic）で起動していることを確認
   ```
   uname -r
   ```
2. サスペンド/復帰を複数回試し、フリーズしないか検証する（[[pc_sleep_resume_freeze]] 参照）。再発したら grub の Advanced options から 6.17.0-40-generic を選んで起動し直す。
3. 動作に問題なければ、残りの hold されているカーネルパッケージ（6.17.0-40 一式）を外す
   ```
   sudo apt-mark unhold linux-image-6.17.0-40-generic linux-modules-6.17.0-40-generic \
     linux-modules-extra-6.17.0-40-generic linux-headers-6.17.0-40-generic
   apt-mark showhold   # 空になっていることを確認
   ```
   - 注意: これを外した後に `apt autoremove` を実行すると 6.17.0-40 が削除され、退避先として使えなくなる。7.0.0-34 の動作確認が済むまでは autoremove を避ける。
4. `do-release-upgrade` を実行（hold が残っていると中断されるため、手順3が前提）
   ```
   sudo do-release-upgrade
   ```
   - `/etc/update-manager/release-upgrades` は `Prompt=lts` 設定済みなので変更不要。
5. アップグレード後、サードパーティリポジトリ（SR Research, CRAN, NeuroDebian, Unity Hub, Dropbox, Chrome, Slack, VSCode, wezterm など `/etc/apt/sources.list.d/` にあるもの）は自動的に無効化されるため、26.04 のコードネーム用エントリを個別に貼り直す必要がある。

**参考:** Secure Boot は無効、DKMS モジュールなし、`/boot` 空き容量十分（`/` パーティションに同居、220GB空き）なので、カーネル入れ替え自体の技術的障害はない。
