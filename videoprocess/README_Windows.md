# Windows での実行手順

処理の内容・オプション・出力・撮影時の注意は [README.md](README.md) を参照。ここでは Windows 10/11 で動かすための違いだけをまとめる。

コマンドはすべて **PowerShell** で実行する想定 (コマンドプロンプトでもほぼ同じ)。

## 1. 必要なソフトのインストール (初回のみ)

PowerShell で以下を実行する。インストール後は **PowerShell を開き直す** (PATH を反映させるため)。

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
winget install -e --id RProject.R
```

- Python は 3.12 を推奨 (Linux 側の .venv と同じ。新しすぎるバージョンだと PyTorch が未対応のことがある)。
- winget が使えない場合は、それぞれ公式サイトからインストーラを入手する。FFmpeg は zip を展開し、`bin` フォルダ (ffmpeg.exe, ffprobe.exe がある場所) を PATH に追加する。

確認:

```powershell
py -3.12 --version
ffmpeg -version
ffprobe -version
```

### Rscript を PATH に通す

R のインストーラは PATH を設定しないので、`Rscript` が見つからない場合は PATH に追加する (バージョン番号は実際のフォルダ名に合わせる)。

```powershell
# 現在のユーザーの PATH に追加 (PowerShell を開き直すと有効)
[Environment]::SetEnvironmentVariable("Path", $env:Path + ";C:\Program Files\R\R-4.5.2\bin", "User")
```

または毎回フルパスで `& "C:\Program Files\R\R-4.5.2\bin\Rscript.exe" ...` と実行してもよい。

R パッケージのインストール:

```powershell
Rscript -e "install.packages(c('readr','dplyr','tidyr','ggplot2'), repos='https://cloud.r-project.org')"
```

## 2. Python 環境の作成 (初回のみ)

```powershell
cd videoprocess
py -3.12 -m venv .venv
.\.venv\Scripts\python -m pip install --upgrade pip
```

### GPU (NVIDIA) を使う場合

**Windows では、そのまま `pip install ultralytics` すると CPU 版の PyTorch が入る。** GPU を使うには、先に CUDA 版の PyTorch を入れておく。

1. https://pytorch.org/get-started/locally/ で「Stable / Windows / Pip / Python / CUDA (最新)」を選び、表示されたコマンドをコピーする。例:
   ```powershell
   .\.venv\Scripts\pip install torch torchvision --index-url https://download.pytorch.org/whl/cu128
   ```
   (`pip3` の部分を `.\.venv\Scripts\pip` に置き換える)
2. その後で残りを入れる:
   ```powershell
   .\.venv\Scripts\pip install ultralytics opencv-python
   ```
3. GPU が使えるか確認 (`True` と出れば OK):
   ```powershell
   .\.venv\Scripts\python -c "import torch; print(torch.cuda.is_available())"
   ```

NVIDIA のドライバが古いと `False` になる。その場合はドライバを更新する (CUDA Toolkit 自体のインストールは不要)。

### CPU のみの場合

```powershell
.\.venv\Scripts\pip install ultralytics opencv-python
```

CPU だと GPU の数十倍かかる。時間がかかりすぎる場合は `--fps 5` に下げる、`--model yolo11n-pose.pt` (軽量モデル) を使う、`--start`/`--end` で区間を絞る、などで短縮できる。

## 3. 使い方

venv の有効化 (`Activate.ps1`) は実行ポリシーで止められることがあるので、`.\.venv\Scripts\python` を直接指定して実行する。

```powershell
cd videoprocess

# 1. キャリブレーション
#    ウィンドウが開くので 手前左 → 手前右 → 奥右 → 奥左 の順にクリックし Enter (r: やり直し, q: 中止)
.\.venv\Scripts\python calibrate.py D:\video\00000.MTS --out calib.json
#    座標が分かっている場合
.\.venv\Scripts\python calibrate.py D:\video\00000.MTS --out calib.json --points 80,950 1900,950 1500,157 477,169
#    → calib.png で格子とテープが重なっているか確認

# 2. 位置推定
.\.venv\Scripts\python track.py D:\video\00000.MTS --calib calib.json --out positions.csv --overlay check.mp4

# 3. 集計 (第3引数はグリッドのセルサイズ m)
Rscript analyze.R positions.csv results 0.5
```

- calibrate.py は背景画像を作るために動画の 10〜130 秒 (既定) を読むので、ウィンドウが開くまで少し時間がかかる。
- 複数行に分けて書きたい場合、PowerShell の行継続文字は `` ` `` (バッククォート)。Linux の `\` は使えない。

## 4. Windows で注意すること

- **ファイルやフォルダのパスに日本語を含めない。** OpenCV は日本語を含むパスに画像・動画を保存できない (エラーにならず黙って失敗することがある)。`D:\video\` のような英数字だけのパスに置く。
- パスに空白が含まれる場合は `"..."` で囲む。
- check.mp4 が「メディア プレーヤー」で再生できない場合は VLC などで開く。
- 分割された .MTS の連結 (PowerShell でもそのまま使える):
  ```powershell
  ffmpeg -i "concat:00000.MTS|00001.MTS" -c copy all.MTS
  ```
- yolo11m-pose.pt は初回実行時に自動でダウンロードされる (ネットワーク接続が必要)。Linux 側からコピーして videoprocess フォルダに置いてもよい。

## よくあるエラー

| 症状 | 原因と対処 |
|---|---|
| `FileNotFoundError: [WinError 2]` | ffmpeg / ffprobe が PATH にない。`ffprobe -version` で確認し、PowerShell を開き直す |
| `Rscript` が見つからない | 「Rscript を PATH に通す」を参照 |
| 処理が極端に遅い | CPU 版 PyTorch が入っている。`torch.cuda.is_available()` を確認し、CUDA 版を入れ直す (`pip uninstall torch torchvision` → 手順 2 の GPU 版) |
| calib.png / check.mp4 ができない | パスに日本語が含まれている |
| `Activate.ps1 を読み込めません` | venv を有効化せず `.\.venv\Scripts\python` で直接実行する |
