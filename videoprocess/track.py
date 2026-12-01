#!/usr/bin/env python3
"""動画から人物の足元位置を推定し、床面座標 (m) の時系列 CSV を出力する.

手順:
  1. ffmpeg でデコード (インターレース解除 yadif, 指定 fps に間引き)
  2. YOLO pose で人物と関節点 (足首) を検出
  3. 足元の画素座標を決める
       x: 左右足首の中点 (足首が見えない場合は bbox の中心)
       y: bbox の下端 (= 靴底。床に接している点)
  4. calibrate.py で求めた射影変換で床面座標 (m) に変換

使い方:
  python track.py VIDEO --calib calib.json --out positions.csv [--overlay check.mp4]

出力 CSV の列:
  frame, time_s, detected, n_person, conf,
  foot_px_x, foot_px_y, x_m, y_m,           # 足元 (推奨値)
  lank_x_m, lank_y_m, rank_x_m, rank_y_m,   # 各足首を床面に投影した参考値 (足首の高さ分, 奥側にずれる)
  bbox_x1, bbox_y1, bbox_x2, bbox_y2
"""
import argparse
import csv
import json
import subprocess

import cv2
import numpy as np
from ultralytics import YOLO

L_ANKLE, R_ANKLE = 15, 16  # COCO keypoint index


def video_info(video):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
         "-show_entries", "format=duration", "-of", "default=nw=1", video], text=True)
    d = dict(line.split("=", 1) for line in out.strip().splitlines())
    return int(d["width"]), int(d["height"]), float(d["duration"])


def read_frames(video, fps, start, end, width, height):
    cmd = ["ffmpeg", "-v", "quiet", "-ss", str(start), "-i", video]
    if end is not None:
        cmd += ["-t", str(end - start)]
    cmd += ["-map", "0:v:0", "-vf", f"yadif,fps={fps}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"]
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE)
    n = width * height * 3
    while True:
        b = p.stdout.read(n)
        if len(b) < n:
            break
        yield np.frombuffer(b, np.uint8).reshape(height, width, 3)
    p.wait()


def to_world(H, pts):
    pts = np.asarray(pts, np.float32).reshape(-1, 1, 2)
    return cv2.perspectiveTransform(pts, H).reshape(-1, 2)


def foot_point(box, kp, kp_conf, min_kp_conf):
    x1, y1, x2, y2 = box
    ank = [kp[i] for i in (L_ANKLE, R_ANKLE) if kp_conf[i] >= min_kp_conf]
    fx = float(np.mean([a[0] for a in ank])) if ank else (x1 + x2) / 2
    return fx, float(y2)


def choose_person(cands, prev_xy, max_dist, size, margin, img_h):
    """対象者を1人選ぶ.
    - 足元が画面下端で切れている検出 (通行人など) と, 領域外(余白付き)の検出は除外
    - 直前位置があれば, max_dist 以内で最も近い候補 (それ以上離れた候補は別人とみなす)
    - 直前位置が無ければ信頼度最大
    """
    inside = [c for c in cands
              if c["box"][3] < img_h - 3
              and -margin <= c["xy"][0] <= size + margin and -margin <= c["xy"][1] <= size + margin]
    if prev_xy is not None:
        inside = [c for c in inside if np.hypot(*(c["xy"] - prev_xy)) <= max_dist]
        return min(inside, key=lambda c: np.hypot(*(c["xy"] - prev_xy)), default=None)
    return max(inside, key=lambda c: c["conf"], default=None)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--calib", default="calib.json")
    ap.add_argument("--out", default="positions.csv")
    ap.add_argument("--fps", type=float, default=10, help="解析するフレームレート (元は 29.97)")
    ap.add_argument("--start", type=float, default=0, help="解析開始秒")
    ap.add_argument("--end", type=float, default=None, help="解析終了秒")
    ap.add_argument("--model", default="yolo11m-pose.pt", help="初回は自動ダウンロード")
    ap.add_argument("--conf", type=float, default=0.3, help="人物検出の信頼度しきい値")
    ap.add_argument("--kp-conf", type=float, default=0.5, help="足首を採用する信頼度しきい値")
    ap.add_argument("--margin", type=float, default=0.5, help="領域外でも対象とみなす余白 (m)")
    ap.add_argument("--max-speed", type=float, default=2.5,
                    help="対象者の最大移動速度 (m/s). これを超える移動は別人とみなす")
    ap.add_argument("--reset-after", type=float, default=3.0,
                    help="この秒数以上見失ったら直前位置を忘れて再探索")
    ap.add_argument("--overlay", help="確認用の描画付き動画 (mp4) を出力")
    args = ap.parse_args()

    with open(args.calib, encoding="utf-8") as f:
        calib = json.load(f)
    H = np.array(calib["homography_img_to_world"], np.float64)
    H_inv = np.linalg.inv(H)
    size = calib["size_m"]

    w, h, dur = video_info(args.video)
    model = YOLO(args.model)

    writer = None
    if args.overlay:
        writer = cv2.VideoWriter(args.overlay, cv2.VideoWriter_fourcc(*"mp4v"), args.fps, (w // 2, h // 2))
        border = to_world(H_inv, [(0, 0), (size, 0), (size, size), (0, size)]).astype(np.int32)

    cols = ["frame", "time_s", "detected", "n_person", "conf", "foot_px_x", "foot_px_y", "x_m", "y_m",
            "lank_x_m", "lank_y_m", "rank_x_m", "rank_y_m", "bbox_x1", "bbox_y1", "bbox_x2", "bbox_y2"]
    prev_xy, prev_t = None, None
    end = args.end if args.end is not None else dur
    total = int((end - args.start) * args.fps)
    with open(args.out, "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(cols)
        for i, img in enumerate(read_frames(args.video, args.fps, args.start, args.end, w, h)):
            t = args.start + i / args.fps
            r = model.predict(img, classes=[0], conf=args.conf, verbose=False)[0]
            cands = []
            if r.boxes is not None and len(r.boxes):
                boxes = r.boxes.xyxy.cpu().numpy()
                confs = r.boxes.conf.cpu().numpy()
                kps = r.keypoints.xy.cpu().numpy()
                kpc = r.keypoints.conf.cpu().numpy() if r.keypoints.conf is not None else np.zeros(kps.shape[:2])
                for b, c, kp, kc in zip(boxes, confs, kps, kpc):
                    fp = foot_point(b, kp, kc, args.kp_conf)
                    cands.append({"box": b, "conf": float(c), "kp": kp, "kc": kc,
                                  "fp": fp, "xy": to_world(H, [fp])[0]})
            if prev_t is not None and t - prev_t > args.reset_after:
                prev_xy = None
            max_dist = 0.3 + args.max_speed * (t - prev_t) if prev_t is not None else np.inf
            sel = choose_person(cands, prev_xy, max_dist, size, args.margin, h)
            row = {k: "" for k in cols}
            row.update(frame=i, time_s=f"{t:.3f}", detected=int(sel is not None), n_person=len(cands))
            if sel is not None:
                prev_xy, prev_t = sel["xy"], t
                row.update(conf=f"{sel['conf']:.3f}",
                           foot_px_x=f"{sel['fp'][0]:.1f}", foot_px_y=f"{sel['fp'][1]:.1f}",
                           x_m=f"{sel['xy'][0]:.3f}", y_m=f"{sel['xy'][1]:.3f}")
                for name, k in (("lank", L_ANKLE), ("rank", R_ANKLE)):
                    if sel["kc"][k] >= args.kp_conf:
                        a = to_world(H, [sel["kp"][k]])[0]
                        row[f"{name}_x_m"], row[f"{name}_y_m"] = f"{a[0]:.3f}", f"{a[1]:.3f}"
                for k, v in zip(("bbox_x1", "bbox_y1", "bbox_x2", "bbox_y2"), sel["box"]):
                    row[k] = f"{v:.1f}"
            out.writerow([row[k] for k in cols])

            if writer is not None:
                vis = img.copy()
                cv2.polylines(vis, [border], True, (0, 255, 255), 2)
                if sel is not None:
                    x1, y1, x2, y2 = sel["box"].astype(int)
                    cv2.rectangle(vis, (x1, y1), (x2, y2), (0, 255, 0), 2)
                    cv2.circle(vis, tuple(int(v) for v in sel["fp"]), 10, (0, 0, 255), -1)
                    label = f"x={sel['xy'][0]:.2f} y={sel['xy'][1]:.2f} m"
                    cv2.putText(vis, label, (x1, max(30, y1 - 10)), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (0, 0, 255), 3)
                cv2.putText(vis, f"t={t:.1f}s", (20, h - 30), cv2.FONT_HERSHEY_SIMPLEX, 1.5, (255, 255, 255), 3)
                writer.write(cv2.resize(vis, (w // 2, h // 2)))

            if i % 100 == 0:
                print(f"\r{i}/{total} frames", end="", flush=True)
    print()
    if writer is not None:
        writer.release()
    print(f"保存: {args.out}")


if __name__ == "__main__":
    main()
