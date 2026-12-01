#!/usr/bin/env python3
"""床面キャリブレーション: 映像上の正方形4隅の画素座標と実寸(m)から射影変換を求める.

使い方:
  # 動画から背景画像(人が消えた中央値画像)を作り、クリックで4隅を指定
  python calibrate.py VIDEO --out calib.json

  # 画素座標を直接指定 (順番: 手前左, 手前右, 奥右, 奥左)
  python calibrate.py VIDEO --out calib.json --points 80,950 1900,950 1500,157 477,169

座標系: 手前左の角を原点 (0,0), X = 右方向, Y = 奥方向 (カメラから遠ざかる向き), 単位 m.
確認用に格子を重ねた画像 (calib.json と同名の .png) を出力する.
"""
import argparse
import json
import subprocess
import sys

import cv2
import numpy as np

CORNER_NAMES = ["手前左 (0,0)", "手前右 (S,0)", "奥右 (S,S)", "奥左 (0,S)"]


def read_frames(video, fps, start, duration, width, height):
    cmd = ["ffmpeg", "-v", "quiet", "-ss", str(start), "-i", video, "-t", str(duration),
           "-map", "0:v:0", "-vf", f"yadif,fps={fps}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = width * height * 3
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield np.frombuffer(b, np.uint8).reshape(height, width, 3)
    p.wait()


def video_size(video):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-of", "csv=p=0", video], text=True)
    w, h = out.strip().splitlines()[0].split(",")
    return int(w), int(h)


def background(video, start, duration):
    w, h = video_size(video)
    frames = list(read_frames(video, 1, start, duration, w, h))
    if not frames:
        sys.exit("フレームを読めませんでした")
    return np.median(np.stack(frames), axis=0).astype(np.uint8)


def click_points(img):
    pts = []
    disp = img.copy()

    def on_mouse(event, x, y, flags, param):
        if event == cv2.EVENT_LBUTTONDOWN and len(pts) < 4:
            pts.append((x, y))
            cv2.circle(disp, (x, y), 6, (0, 0, 255), 2)
            cv2.putText(disp, str(len(pts)), (x + 8, y - 8), cv2.FONT_HERSHEY_SIMPLEX, 1, (0, 0, 255), 2)

    win = "click corners: near-left, near-right, far-right, far-left (Enter=OK, r=reset, q=quit)"
    cv2.namedWindow(win, cv2.WINDOW_NORMAL)
    cv2.setMouseCallback(win, on_mouse)
    print("クリック順:", " → ".join(CORNER_NAMES))
    while True:
        cv2.imshow(win, disp)
        k = cv2.waitKey(20) & 0xFF
        if k == ord("r"):
            pts.clear()
            disp[:] = img
        elif k == ord("q"):
            sys.exit("中断しました")
        elif k in (13, 10) and len(pts) == 4:
            break
    cv2.destroyAllWindows()
    return pts


def draw_grid(img, H_inv, size, step=0.5):
    out = img.copy()
    ticks = np.arange(0, size + 1e-9, step)
    for t in ticks:
        for a, b in (((t, 0), (t, size)), ((0, t), (size, t))):
            seg = np.array([a, b], np.float32).reshape(-1, 1, 2)
            p = cv2.perspectiveTransform(seg, H_inv).reshape(-1, 2).astype(int)
            cv2.line(out, tuple(p[0]), tuple(p[1]), (0, 255, 255), 2 if t in (0, size) else 1)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--out", default="calib.json")
    ap.add_argument("--size", type=float, default=3.0, help="正方形の一辺 (m)")
    ap.add_argument("--points", nargs=4, metavar="X,Y", help="4隅の画素座標 (手前左 手前右 奥右 奥左)")
    ap.add_argument("--bg-start", type=float, default=10, help="背景画像に使う区間の開始秒")
    ap.add_argument("--bg-duration", type=float, default=120, help="背景画像に使う区間の長さ (秒)")
    args = ap.parse_args()

    bg = background(args.video, args.bg_start, args.bg_duration)
    if args.points:
        img_pts = [tuple(float(v) for v in p.split(",")) for p in args.points]
    else:
        img_pts = click_points(bg)

    s = args.size
    world_pts = [(0, 0), (s, 0), (s, s), (0, s)]
    H = cv2.getPerspectiveTransform(np.float32(img_pts), np.float32(world_pts))

    calib = {
        "video": args.video,
        "size_m": s,
        "image_points": [list(map(float, p)) for p in img_pts],
        "world_points": [list(map(float, p)) for p in world_pts],
        "corner_order": CORNER_NAMES,
        "homography_img_to_world": H.tolist(),
    }
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(calib, f, ensure_ascii=False, indent=2)

    check = draw_grid(bg, np.linalg.inv(H), s)
    png = args.out.rsplit(".", 1)[0] + ".png"
    cv2.imwrite(png, check)
    print(f"保存: {args.out}, 確認画像: {png}")


if __name__ == "__main__":
    main()
