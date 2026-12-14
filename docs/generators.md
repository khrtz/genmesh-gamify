# 生成側の注意 / Notes on the generators

genmesh-gamify は生成器に依存しません。入力は高ポリのメッシュ（.glb .gltf .fbx .obj .ply .stl）なら何でもよく、生成器のモデルや API を呼ぶこともありません。このページは、生成側で実際に引っかかった点の記録です。数値は、このライブラリの元になったプロジェクトで 2026 年 11 月に記録したものです。

genmesh-gamify does not depend on a generator: any high-poly mesh file is accepted and no generator
model or API is called. This page records what tripped us up on the generator side (November 2026,
in the project this library was extracted from).

## Hunyuan3D 2.1（ComfyUI の標準ノード）

- **10 GB の GPU では latent の解像度を 2048 にする。** ComfyUI 0.15.1 の標準ノード（`EmptyLatentHunyuan3Dv2` の `resolution`）で、4096 と 3072 は `expected 2, got 1` で失敗し、2048 だけが通りました。原因は、空き VRAM が足りないと ComfyUI が条件付きと無条件の計算を分けてしまい、Hunyuan3D 2.1 の DiT が両方を一緒に必要とするため（`context.chunk(2)` で失敗）と見ています（スクリプトのコメントの記述で、実測の切り分けはしていません）。GPU が空いているときは 4096 で通った記録もあります。
- **生成の前に GPU が空くのを待つ。** ComfyUI のキューが空で、使用中の VRAM が 3,500 MB 未満の状態が 4 回続くまで待ってから投げ、失敗したら 240 秒待って再試行（最大 6 回）、という手順で安定しました。
- 1 体の生成は約 8.5 分（GPU が空いているとき）、生の出力は約 30.8 万面でした。形だけが出力され、質感は作られません。
- 入力画像は白背景を外し、正方形のキャンバスの中央に 15 % の余白を取って置きました（Hunyuan3D 自身の前処理と同じ約束）。
- **ライセンス：** Tencent Hunyuan 3D Community License。**EU・英国・韓国では、モデルだけでなく出力物も使えません。** 月間利用者が 100 万を超える場合は別途申請が必要です。世界に向けて配布するゲームに使う場合は、ライセンスを読んだうえで、他の生成器の出力に差し替える選択肢を持っておくことを勧めます。

English summary:

- On a 10 GB GPU, set the shape latent resolution to 2048. With ComfyUI 0.15.1's built-in nodes,
  4096 and 3072 failed with `expected 2, got 1`; 2048 worked. The likely cause (from code comments,
  not isolated by measurement) is that ComfyUI splits the conditional and unconditional passes when
  free VRAM is short, while the Hunyuan3D 2.1 DiT needs both together.
- Wait for the GPU before queueing: an empty queue and less than 3,500 MB of VRAM in use, four
  readings in a row; on failure wait 240 s and retry, at most 6 times.
- About 8.5 minutes per shape on a free GPU; the raw output was about 308k faces, shape only.
- License: Tencent Hunyuan 3D Community License. **In the EU, the UK and South Korea, the outputs
  may not be used either**, not just the model. Over 1 million monthly users needs a separate
  request. Keep a path to swap in another generator for a worldwide release.

## Tripo（Studio、Web）

- 四角形（quad）で生成すると、出力は GLB ではなく FBX（とテクスチャのフォルダ）で届きました。`gamify lowpoly` は FBX をそのまま読めます。
- 出力は Z 上・-Y 正面、最下点が z = 0、どの部品も一番長い辺が約 0.98 に正規化されていました。部品どうしの大きさの比は出力からは分からないので、`--height` で実寸に直します。
- 四角形の出力でも、目・口・肩・ひじ・ひざのまわりに輪になった流れはありませんでした。関節の輪が要るなら、自動リトポロジー（QuadriFlow を含む）では保証されません。

English summary: quad output arrived as FBX (readable by `gamify lowpoly`), normalised so the
longest side is about 0.98 with z = 0 at the bottom (use `--height`); even the quad output had no
edge loops around the joints.

## TRELLIS などその他

このライブラリでは、生成器ごとの特別な処理はしていません。浮遊する小さな殻（最大の殻の 2 % 未満の頂点数）を捨て、重複頂点を溶接してから再メッシュするので、出力の作法の違いの多くはここで吸収されます。

No generator-specific code paths: floating shells under 2 % of the largest shell are dropped and
duplicate vertices are welded before remeshing, which absorbs most output differences.
