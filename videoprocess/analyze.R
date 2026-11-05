#!/usr/bin/env Rscript
# track.py が出力した positions.csv を集計する.
#   Rscript analyze.R positions.csv [出力ディレクトリ] [セルサイズ(m)]
# 出力:
#   occupancy_grid.csv  … セルごとの滞在時間 (秒) と割合
#   summary.csv         … 検出率・移動距離などの要約
#   occupancy.png       … 滞在時間ヒートマップ
#   trajectory.png      … 軌跡
#   timeseries.png      … x, y の時系列

suppressPackageStartupMessages({
  library(readr)
  library(dplyr)
  library(tidyr)
  library(ggplot2)
})

args <- commandArgs(trailingOnly = TRUE)
in_csv  <- if (length(args) >= 1) args[1] else "positions.csv"
out_dir <- if (length(args) >= 2) args[2] else "results"
cell    <- if (length(args) >= 3) as.numeric(args[3]) else 0.5
size    <- 3.0          # 領域の一辺 (m)
smooth_half_s <- 0.4    # 移動中央値の半幅 (秒). 0 で平滑化なし
max_gap_s <- 0.5        # これ以下の欠損は線形補間

dir.create(out_dir, showWarnings = FALSE, recursive = TRUE)

d <- read_csv(in_csv, show_col_types = FALSE) |>
  arrange(time_s)
dt <- median(diff(d$time_s))

# 短い欠損の補間 → 移動中央値で平滑化
interp_short <- function(t, v, max_gap) {
  ok <- !is.na(v)
  if (sum(ok) < 2) return(v)
  out <- approx(t[ok], v[ok], xout = t)$y   # 先頭・末尾の外挿はしない (NA)
  # 前後の有効値の間隔が max_gap を超える欠損は NA のまま
  tv <- t[ok]
  j <- findInterval(t, tv)                  # 直前の有効値の番号 (0 = なし)
  gap <- ifelse(j >= 1 & j < length(tv), tv[pmin(j + 1, length(tv))] - tv[pmax(j, 1)], Inf)
  out[is.na(v) & gap > max_gap] <- NA
  out
}
d <- d |>
  mutate(x = interp_short(time_s, x_m, max_gap_s),
         y = interp_short(time_s, y_m, max_gap_s))
# 時間窓 ±smooth_half_s の移動中央値 (外れ値・数フレームの誤検出を除去).
# 欠損の前後の値も窓に含めるので, 見失い直後の誤検出も抑えられる. 欠損は欠損のまま
rollmed_time <- function(t, v, half) {
  ok <- which(!is.na(v))
  out <- v
  for (i in ok) {
    w <- ok[abs(t[ok] - t[i]) <= half + 1e-9]
    out[i] <- median(v[w])
  }
  out
}
if (smooth_half_s > 0) {
  d <- d |> mutate(x = rollmed_time(time_s, x, smooth_half_s),
                   y = rollmed_time(time_s, y, smooth_half_s))
}

d <- d |>
  mutate(inside = !is.na(x) & x >= 0 & x <= size & y >= 0 & y <= size)

# グリッド集計 (領域内のフレームのみ). 各フレームは dt 秒を代表する
breaks <- seq(0, size, by = cell)
nb <- length(breaks) - 1
grid <- d |>
  filter(inside) |>
  mutate(ix = pmin(findInterval(x, breaks, rightmost.closed = TRUE), nb),
         iy = pmin(findInterval(y, breaks, rightmost.closed = TRUE), nb)) |>
  count(ix, iy, name = "frames") |>
  complete(ix = 1:nb, iy = 1:nb, fill = list(frames = 0)) |>
  mutate(x_min = breaks[ix], x_max = breaks[ix + 1],
         y_min = breaks[iy], y_max = breaks[iy + 1],
         seconds = frames * dt,
         prop = frames / sum(frames)) |>
  arrange(iy, ix)
write_csv(grid, file.path(out_dir, "occupancy_grid.csv"))

# 要約
v <- d |> filter(!is.na(x))
step <- sqrt(diff(v$x)^2 + diff(v$y)^2)
step <- step[diff(v$time_s) <= max_gap_s + 1e-9]   # 欠損をまたぐ移動は除外
summary_tbl <- tibble(
  total_s      = nrow(d) * dt,
  detected_s   = sum(!is.na(d$x)) * dt,
  inside_s     = sum(d$inside) * dt,
  path_length_m = sum(step),
  mean_x = mean(v$x), mean_y = mean(v$y),
  sd_x = sd(v$x), sd_y = sd(v$y)
)
write_csv(summary_tbl, file.path(out_dir, "summary.csv"))
print(summary_tbl)

# 図: y はカメラから遠ざかる方向. 上が奥 (画面の奥) になるように描く
base <- list(
  coord_fixed(xlim = c(0, size), ylim = c(0, size), expand = FALSE),
  labs(x = "x (m) 左 → 右", y = "y (m) 手前(カメラ側) → 奥"),
  theme_minimal(base_family = "sans")
)

p1 <- ggplot(grid) +
  geom_rect(aes(xmin = x_min, xmax = x_max, ymin = y_min, ymax = y_max, fill = seconds)) +
  geom_text(aes(x = (x_min + x_max) / 2, y = (y_min + y_max) / 2,
                label = sprintf("%.1f", seconds)), size = 3) +
  scale_fill_viridis_c(name = "滞在時間 (s)") +
  base + ggtitle(sprintf("滞在時間 (セル %.2f m)", cell))
ggsave(file.path(out_dir, "occupancy.png"), p1, width = 6, height = 5.5, dpi = 150)

p2 <- ggplot(v, aes(x, y, colour = time_s)) +
  annotate("rect", xmin = 0, xmax = size, ymin = 0, ymax = size, fill = NA, colour = "grey40") +
  geom_path(aes(group = cumsum(c(1, diff(time_s) > max_gap_s + 1e-9)))) +
  scale_colour_viridis_c(name = "時刻 (s)") +
  base + ggtitle("軌跡")
ggsave(file.path(out_dir, "trajectory.png"), p2, width = 6, height = 5.5, dpi = 150)

p3 <- d |>
  select(time_s, x, y) |>
  pivot_longer(c(x, y), names_to = "axis", values_to = "m") |>
  ggplot(aes(time_s, m, colour = axis)) +
  geom_line(na.rm = TRUE) +
  labs(x = "時刻 (s)", y = "位置 (m)") +
  theme_minimal(base_family = "sans")
ggsave(file.path(out_dir, "timeseries.png"), p3, width = 8, height = 3.5, dpi = 150)

cat("保存:", out_dir, "\n")
