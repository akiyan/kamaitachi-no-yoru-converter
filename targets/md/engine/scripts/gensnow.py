#!/usr/bin/env python3
# 遠景ベース雪アニメを 64x64 パターン × N コマの ROM タイル列へ焼く。
#   出力1: res/snow_tiles.bin      遠景のみ（4bpp, 32byte/タイル。1コマ=64タイル。象限×VDP順）
#   出力2: res/snow_mid_tiles.bin  パターンM＝遠景＋各象限に MIDDLESNOW の "+" を焼いたもの（同レイアウト）
# 動き(v10): 基本ドリフト(-2,+2.5) + フレーム毎ランダム(ブラウン橋=Nコマでループ)。1px 3色3種(暗め)。
# 画面表示: 32x32スプライト8x7=56枚で敷き詰め。各スプライトは 64x64 の象限(scol%2,srow%2)を参照。
# MIDDLESNOW(中近景): 追加スプライトは使わず、遠景グリッドのスプライトのうち中粒がいるセルだけ
#   参照タイルを SNOW_PAT_BASE→MID_PAT_BASE(=パターンM)へ差し替える「アクティブブロックスライド」方式。
#   全中粒は同位相(=同じサブセル offset)なので、M は各象限に同一 offset の "+" を1つずつ焼けば足りる。
import os, sys
import numpy as np

ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT=f"{ROOT}/res/snow_tiles.bin"
OUTM=f"{ROOT}/res/snow_mid_tiles.bin"

NF=128; P=64                       # vy=2.5 を綺麗にループ: 128の倍数(128*2.5=320=5*64)。ROM節約で128。
# 3色3種(1px, 暗め。最大でも中): (パレットindex, 個数)  ← index は PAL0 の 1..3
KINDS=[(1,12),(2,16),(3,20)]        # index1=暗12 / index2=中16 / index3=中明(最大)20 ← 明るい割合UP
BASE=(-2.0,2.5); JIT=0.5

# --- MIDDLESNOW "+" の運動（main.c と一致させる。1/16px 固定小数の整数漸化式）---
# main.c: gMid=(P<<4); 毎フレーム gMid=(gMid-24)&4095 (x) / (gMid+40)&3583 (y)。
#   MID_VX=-24(=-1.5px) / MID_VY=+40(=+2.5px)。初期サブ offset=16px、P≡16(mod32) 起点で全中粒同位相。
# サブセル offset = (gMid>>4)&31。M はこの offset の "+" を各象限に焼く。
MID_ARM=4; MID_CTR=5                 # PAL0 index4=腕 / index5=中心(明)

rom=64*NF*32
print(f"snow ROM: 遠景{rom}B + M{rom}B = {2*rom*8/1e6:.2f} Mbit ({NF}コマ x2)"+("  ★16Mbit超!" if 2*rom*8>16e6 else ""))

rng=np.random.RandomState(23)
def bridge(n,a):
    s=rng.uniform(-a,a,n); w=np.concatenate([[0.0],np.cumsum(s)])
    return w[:n]-(np.arange(n)/n)*w[n]
dots=[]  # (x0,y0,idx,bx,by)
counts=[]
for (idx,nd) in KINDS:
    for _ in range(nd):
        dots.append((rng.uniform(0,P),rng.uniform(0,P),idx,bridge(NF,JIT),bridge(NF,JIT)))
    counts.append((idx,nd))

def pattern(f):                    # 64x64 の index バッファ(0=空, 1..3=雪)
    b=np.zeros((P,P),np.uint8)
    for (x0,y0,idx,bx,by) in dots:
        x=int(round(x0+BASE[0]*f+bx[f]))&63; y=int(round(y0+BASE[1]*f+by[f]))&63
        if idx>b[y,x]: b[y,x]=idx
    return b

def mid_offset(f):                 # フレーム f の "+" サブセル offset (mx,my)∈[0,32) — main.c と同一漸化式
    gx=(256-24*f)%4096; gy=(256+40*f)%3584
    return ((gx>>4)&31, (gy>>4)&31)

def mpattern(f):                   # パターンM: 遠景 + 各象限(2x2)に同一 offset の "+"
    b=pattern(f).copy()
    mx,my=mid_offset(f)
    for qy in (0,1):
        for qx in (0,1):
            ox,oy=qx*32, qy*32
            cx,cy=ox+mx, oy+my
            for (dx,dy,c) in [(0,-1,MID_ARM),(-1,0,MID_ARM),(0,0,MID_CTR),(1,0,MID_ARM),(0,1,MID_ARM)]:
                x,y=cx+dx,cy+dy
                if ox<=x<ox+32 and oy<=y<oy+32: b[y,x]=c   # 象限にクリップ(境界跨ぎは端が僅かに欠ける)
    return b

def tile_bytes(buf,tx,ty):         # buf(64x64) の 8x8 タイル(tx,ty)を 4bpp 32byte へ
    out=bytearray(32)
    for py in range(8):
        for px in range(8):
            v=int(buf[ty*8+py, tx*8+px])&0xF
            bi=py*4+(px>>1)
            if px&1: out[bi]=(out[bi]&0xF0)|v
            else:    out[bi]=(out[bi]&0x0F)|(v<<4)
    return bytes(out)

def blob_of(patfn):                # 1コマ64タイルを象限順[Q00,Q10,Q01,Q11]・各象限VDP順(ltx*4+lty)で並べる
    blob=bytearray()
    for f in range(NF):
        buf=patfn(f)
        for sr in (0,1):
            for sc in (0,1):
                for ltx in range(4):
                    for lty in range(4):
                        blob+=tile_bytes(buf, sc*4+ltx, sr*4+lty)
    return blob

blob=blob_of(pattern); open(OUT,"wb").write(blob)
blobm=blob_of(mpattern); open(OUTM,"wb").write(blobm)
tot=sum(c for _,c in counts)
print("64x64内:", " / ".join(f"index{i}:{c}個" for i,c in counts), f"= 計{tot}個 → 画面(x16)={tot*16}個")
print(f"wrote {OUT}: {len(blob)} byte / {OUTM}: {len(blobm)} byte ({NF}コマ x 64タイル)")
print("MIDDLESNOW: PAL0 index4/5 の '+'(3x3,中心明) を各象限に同位相で焼込み。main.c がアクティブセルで参照。")
print("PAL0 index1..3 に雪色を設定(暗/中/中明)。base=(-2,+2.5)+ブラウン橋±0.5, NF=%d でループ"%NF)
