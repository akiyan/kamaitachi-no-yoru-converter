# Silhouette extraction notes

## OL three-person staircase silhouette

The OL three-person silhouette in `sources/silhouette01.png` is not silhouette
control input `0x02D`.  The correct ROM-derived silhouette is:

- control input: `0x0D0`
- frame: `0x101`
- sprite size: small, 16x16
- source files:
  - `refs/kamaitachi-sfc-english/silhouettes/output/0x0D0 silh code input/silh code input 0x0D0 gfx data.2bpp`
  - `refs/kamaitachi-sfc-english/silhouettes/output/0x0D0 silh code input/silh frame 0x101 X Y data.bin`
  - `refs/kamaitachi-sfc-english/silhouettes/output/0x0D0 silh code input/silh frame 0x101 raw OAM data.bin`

The useful rendered mask has bbox `92x82+91+89` on the 256x224 SNES screen.
This matches the purple silhouette region in `sources/silhouette01.png` after
resizing the source capture to 256x224.

Render the extracted silhouette:

```sh
python3 tools/render_silhouettes.py \
  --mode oam \
  --out-dir out/silhouettes_final_ol3 \
  'refs/kamaitachi-sfc-english/silhouettes/output/0x0D0 silh code input/silh frame 0x101 raw OAM data.bin'
```

The game screenshot has the stair rail in front of the silhouette.  A simple
background-plus-silhouette composite verifies the extracted silhouette's shape
and placement, but it does not reproduce foreground priority unless the rail is
separated as a foreground layer.

## Matching algorithm

When a screenshot contains an unknown silhouette:

1. Resize the screenshot to the raw SNES screen size, 256x224.
2. Extract a broad target mask for the purple/blue silhouette pixels.  For the
   OL three-person example, pixels where `b > r * 1.12`, `b > g * 1.07`,
   `r < 105`, and `g < 100` worked well after limiting to the broad staircase
   region.
3. Render candidate silhouette frames from decompressed `.2bpp`, `X Y data.bin`,
   and `raw OAM data.bin`, not from `converted tilemap.bin`.
4. Rank candidates first by rendered mask bbox and area, then by overlap with
   the target mask.  The correct candidate for the OL three-person screenshot
   ranked first by bbox: `0x0D0/frame 0x101`.

The helper `tools/find_silhouette_match.py` implements this ranking.

## Full export

Render all decompressed silhouette frames as one purple-alpha PNG per frame:

```sh
python3 tools/render_all_silhouettes.py --clean
```

Output goes to `out/silhouette/*.png`.  Filenames include:

- four-digit sequence number
- silhouette control input
- frame ID
- pointer-table input value
- OAM/GFX/X-Y grid pointers
- rendered bbox

The current decompressed reference data produces 940 PNG files, matching the
940 frame rows in `silhouette pointer table.txt`.
