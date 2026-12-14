# genmesh-gamify

<p>
  日本語 ・ <a href="README.en.md">English</a>
</p>

<p>
  <img alt="license MIT" src="https://img.shields.io/badge/license-MIT-1f5fd6?style=flat-square">
  <img alt="Blender 5.x" src="https://img.shields.io/badge/Blender-5.x-555555?style=flat-square">
  <img alt="Python 3.10-3.13" src="https://img.shields.io/badge/Python-3.10%E2%80%933.13-555555?style=flat-square">
</p>

画像から 3D を作る生成器（Hunyuan3D、Tripo、TRELLIS など）が出す高ポリのメッシュを、ゲームで使える形に直す Blender 用のスクリプト群です。低ポリ化と UV、焼いたマップ、焼いた位置から塗る領域マスク、検査レポートまでを、1 段 1 コマンドで行います。

![高ポリの入力、gamify lowpoly の低ポリと UV、gamify bake の法線・AO マップを貼った同じ低ポリ](docs/images/hero.png)

<sub>入力は Blender で手続きに作ったデモの形（`gamify demo creature`）です。生成器の出力は同梱していません。</sub>

---

## 何が解けるのか

生成器が出すのは「高ポリの形」だけです。数十万面の三角形の殻で、UV も、面の流れも、色分けもありません。ゲームに入れるには、後の工程が全部要ります。

| 要ること | 手作業や既存の道具だと | genmesh-gamify |
| --- | --- | --- |
| 面数を予算に収める | Decimate や QuadriFlow を手で回す。生成物にはひびや自己交差があり、ボクセル再メッシュの直後でも QuadriFlow は「多様体でない」と止まった（原因は 0.1 mm 未満の辺） | ボクセル再メッシュで閉じた殻にし、QuadriFlow が嫌う 0.1 mm 未満の辺を溶接してから QuadriFlow。形が崩れたら（角が縮むなど）自動で Decimate に切り替える |
| 細部を残す | 選択 → アクティブの焼き付けを設定して回す | 法線・AO・曲率を焼き、**テクセルごとの元の位置と法線**も `.npy` に焼く |
| 部位ごとに色や材質を分ける | 設定画を正面から投影するか、手で塗る。投影だと縁が三角形の辺に沿ってギザギザになり、背面は正面の色の写しになる | 焼いた位置と法線に対する条件（高さ、向き、球、カプセル、輪郭の幅、曲率）を JSON / YAML に書くと、テクセルごとに塗る。縁はテクセル解像度の曲線になり、背面も条件どおりに塗られる |
| 出来を確かめる | 目で見る | 面数、多様体、向き、UV の重なり、マップの大きさ、（リグ付きなら）床へのめり込み・ループのつなぎ目・足の滑り（接地足の速さとゲームの移動速度の差）を合否で出す |

![同じ正面の情報から塗った領域。上は面ごとの正面投影、下はテクセルごとの gamify regions。正面、背面、ベルトの横の拡大](docs/images/regions_compare.png)

<sub>上の段は、正面の画像を Y 方向に投影して面ごとに 1 色を決める旧来のやり方です。ベルト（青）の縁が三角形の辺でギザギザになり、背面には正面の腹の色が写り、背中の帯は出ません。下の段は同じ領域を焼いた位置から塗ったものです。</sub>

## インストール

Blender 5.x（5.1.2 で確認）が要ります。Blender の Python に入っている numpy をそのまま使い、Blender 側に追加で入れるものはありません。

```bash
pip install git+https://github.com/khrtz/genmesh-gamify
```

YAML の領域定義を使うなら `pip install "genmesh-gamify[yaml] @ git+https://github.com/khrtz/genmesh-gamify"` です。

Blender は次の順で探します。`--blender PATH`、環境変数 `GENMESH_BLENDER`、`PATH` 上の `blender`、Windows と macOS の既定のインストール先。

```bash
gamify which-blender
```

pip を使わずに、Blender から直接呼ぶこともできます（引数は同じです）。

```bash
blender -b --factory-startup --python src/genmesh_gamify/blender/entry.py -- lowpoly in.glb out/ --tris 8000
```

## 使い方

デモの入力を作り、全段を通します（Blender はすべて `-b` のバックグラウンドで動き、窓は出ません）。

```bash
gamify demo creature work/creature.glb
gamify run work/creature.glb work/creature --tris 8000 \
    --spec examples/regions/creature.json --config examples/verify/static.json
```

`work/creature/` にできるもの:

| ファイル | 中身 |
| --- | --- |
| `creature_low.glb` | 低ポリ（三角形、UV、滑らかな陰影） |
| `creature.blend` | 高ポリ（隠し）と低ポリ。焼き直し用 |
| `creature_normal.png` / `_ao.png` / `_curvature.png` | 接空間の法線（OpenGL 規約）、AO、曲率（0.5 が平ら） |
| `creature_position.npy` / `_object_normal.npy` / `_coverage.npy` | テクセルごとの高ポリの位置（m）と法線、UV の島の内側か |
| `creature_mask0.png` | 領域マスク（RGBA に 4 領域ずつ） |
| `*_lowpoly.json` / `*_bake.json` / `*_regions.json` | 各段の記録（面数、変換、形の誤差、時間、領域の割合） |
| `creature_verify.md` / `creature_low_verify.json` | 検査レポート |

段ごとに呼ぶこともできます。

```bash
gamify lowpoly in.glb out/ --name hero --tris 12000 --height 1.8
gamify bake out/hero.blend --size 2048
gamify regions out/hero_bake.json --spec regions.yaml        # Blender なしで動く
gamify verify out/hero_low.glb --bake out/hero_bake.json --tris 12000 --markdown out/report.md
```

![焼いたマップ。法線、AO、曲率、テクセルごとの位置、物体空間の法線、位置から塗った領域](docs/images/maps.png)

## 領域の定義

領域は、焼いた位置と法線に対する条件で宣言します。作業座標は `gamify lowpoly` が決めます（m、Z 上、-Y が正面、最下点が z = 0、底の中心が原点。入力からの変換は `*_lowpoly.json` の `transform` にあります）。

```yaml
soft: 0.006                    # 縁のぼかしの幅（m）
regions:
  - name: horn                 # 角：頭から生えたカプセルの中で、頭蓋の球の外
    where:
      capsule: {a: [0.085, 0.069, 1.107], b: [0.17, 0.109, 1.307], radius: 0.055, mirror: x}
      not: {sphere: {center: [0, 0.049, 0.997], radius: 0.168}}
  - name: belt                 # 胴を一周する帯（後に書いた領域が前の領域を削る）
    where:
      height: {min: 0.41, max: 0.47}
      range: {axis: x, abs: true, max: 0.25}
  - name: stripe               # 背中の帯：高さで幅が変わる輪郭 × 後ろ向きの面
    where:
      profile: {along: z, across: x, points: [[0.49, 0.02], [0.71, 0.045], [0.91, 0.03]]}
      facing: {direction: back, min: 0.3}
```

| 条件 | 引数 | 使いどころ |
| --- | --- | --- |
| `height` / `range` | `min` `max`、`axis`、`relative`（0..1）、`abs` | 帯、地面際、上半分 |
| `facing` | `direction`（`up` `down` `front` `back` `left` `right` か `[x,y,z]`）、`min` `max` | 上を向いた面の苔、背面だけ |
| `sphere` / `capsule` / `box` / `plane` | 中心と半径、線分と半径、箱、平面 | 角、爪、手首の枷、頭 |
| `profile` | `along` `across` `points: [[t, 半幅], ...]` | 陣羽織や腰布のような板、背中の帯 |
| `curvature` / `ao` | `min` `max` | 凹みの汚れ、隙間の暗がり |
| `all` / `any` / `not` | 条件のリスト | 組み合わせ（1 つの辞書に複数の条件を書くと `all`） |

幾何の条件は `mirror: x` で片側だけ書けます。各領域は書いた順に評価し、`mode: over`（既定）は前の領域からその分を削り、`mode: add` は削りません。UV の島の外は、近いテクセルの値で埋めます（ミップマップで縁が黒くにじまないように）。例は [examples/regions](examples/regions) にあります。

## Python の API

純粋な Python の部分（領域の評価、マップと UV の計算、検査の数値、レポート）は Blender なしで使えます。

```python
from genmesh_gamify import Fields, load_region_spec, paint_regions
from genmesh_gamify.bakeio import load_fields, write_regions

fields = load_fields("out/hero_bake.json")          # 位置・法線・被覆・AO・曲率
result = paint_regions(load_region_spec("regions.yaml"), fields)
result.masks["belt"]       # (H, W) float32, 0..1
result.share               # UV の島の中での各領域の割合（"base" を含む）
write_regions(result, "out", "hero")
```

| 名前 | 中身 |
| --- | --- |
| `paint_regions(spec, fields)` / `evaluate(cond, fields)` | 領域を塗る / 1 つの条件の重み |
| `RegionSpec.from_dict` / `load_region_spec` | 定義の読み込みと検証（`RegionSpecError`） |
| `uv_stats(uv_tris)` | UV の範囲外・裏返り・使用率・重なり |
| `mesh_stats(v, f, weld_tol)` / `weld` | 連結成分、穴、非多様体の辺、縮退、符号付き体積 |
| `triangle_quality(v, f)` | 辺の長さの変動係数、薄い三角形の割合 |
| `stance_velocities` / `loop_closure` / `max_frame_drift` | 接地足の速さ、ループのつなぎ目、足のずれ |
| `Report` / `Gate` | 合否の記録、JSON と Markdown |
| `LowpolyConfig` / `BakeConfig` / `VerifyLimits` / `RegionDefaults` | 名前付きの既定値（根拠は各フィールドの説明） |

## 工程

![工程の図。入力の高ポリ、gamify lowpoly、bake、regions、verify](docs/images/pipeline.png)

1. **lowpoly**：メッシュを結合し、重複頂点を溶接し、最大の殻の 2 % 未満の浮遊物を捨てる。`--height` で実寸に直し、底を z = 0 に置く。身長の 1/300（1.8 m で 6 mm）のボクセルで再メッシュし、QuadriFlow で四角形主体に張り直す（目標の 85 % に届かなければ 1 回だけ目標を上げてやり直す）。高ポリとの距離の 99.9 % 点が身長の 2 % を超えたら QuadriFlow を捨てて Decimate。三角形にし、法線を割らずに滑らかな陰影にし（輪郭線用の外殻を閉じたままにするため）、Smart UV Project で開く。
2. **bake**：Cycles の「選択 → アクティブ」で、ケージを身長の 1/150 押し出して焼く。法線と AO のほか、Geometry ノードの Position と Normal を Emission で焼いて float の配列に保存する。島の外を含まない被覆マスクは、余白 0 で白を焼いて取る。
3. **regions**：上の定義をテクセルごとに評価する（numpy のみ）。
4. **verify**：GLB や .blend を読み直して検査する。

## 検査

| 群 | 項目 | 合格の条件 |
| --- | --- | --- |
| mesh | `triangle_budget`、`non_manifold_edges`、`degenerate_triangles`、`closed_mesh_faces_outward`、`rest_pose_below_floor_mm` | 予算以内、0、0、閉じていれば体積が正、5 mm 以内 |
| uv | `uv_present`、`uv_in_unit_square`、`uv_overlap` | UV がある、0..1 の外に頂点がない、重なり 0.1 % 以下 |
| maps | `maps_present`、`maps_size` | マニフェストのファイルがすべてあり、指定の大きさ |
| anim | `duration_<clip>`、`required_bones`、`weights_nan` / `_zero` / `_normalised` | 長さ ±0.02 s、骨がある、重みの合計 1 ± 0.001 |
| anim | `floor_penetration_mm` | 全クリップの全フレームで、皮付きの体が床から 5 mm 以内 |
| anim | `idle_foot_drift_mm_per_frame` | 待機中の接地足のずれ 1.0 mm/フレーム以下 |
| anim | `loop_closure_<clip>_mm` | 最初と最後のフレームで全関節の差 2.0 mm 以下 |
| anim | `<clip>_stance_moves_backwards`、`_stance_steady_speed`、`_speed_matches_game` | 接地足が後ろへ動く、速さのばらつき 25 % 以内、ゲームの移動速度と ±10 % 以内 |

アニメーションの検査は、設定（[examples/verify/walker.json](examples/verify/walker.json)）に `animation` を書いたときだけ行います。足の骨の名前、正面の向き、ゲームでの移動速度とモデルからの倍率を設定で渡すので、骨の名前の規約には依存しません。

![検査レポートの例。床へのめり込みと移動速度の 2 項目が不合格](docs/images/verify_report.png)

<sub>`gamify demo walker-faulty` は、接地中の足を 12 mm 沈め、歩幅を 2 割縮めたデモです。21 項目中、その 2 項目だけが落ちます。</sub>

## 実測

### デモの入力を全段に通した結果

条件：Blender 5.1.2、AMD Ryzen 9 5900X（12 コア）、Windows 11。焼き付けは CPU、2048 px、64 サンプル。入力は `gamify demo` で作った手続きの形（seed 0）で、生成器の出力ではありません。

| | 生き物（`creature`） | 岩（`rock`） |
| --- | --- | --- |
| 高ポリの三角形 | 390,028 | 327,680 |
| 予算 → 低ポリの三角形 | 8,000 → 8,000 | 4,000 → 4,000 |
| 低ポリの作り方 | Decimate（QuadriFlow は形の検査で却下。距離の 99.9 % 点 119 mm が上限 26 mm を超えた） | QuadriFlow（予算を 1.2 % 超えた分を Decimate で削る） |
| 高ポリから低ポリまでの距離：平均 / 95 % 点 / 最大 | 0.28 / 0.69 / 9.7 mm（身長 1.31 m） | 2.3 / 6.3 / 17.3 mm（高さ 0.82 m） |
| 薄い三角形（最小角 20° 未満）の割合 | 9.4 % | 0.25 % |
| `lowpoly` の時間 | 22 秒 | 61 秒 |
| `bake` の時間（6 種） | 29 秒 | 27 秒 |
| `regions` の時間（numpy、2048²。4 領域 / 3 領域） | 5.6 秒 | 4.1 秒 |
| `verify` | 10 / 10 合格 | 10 / 10 合格 |

`run` 全体の実時間は、生き物で 68 秒でした（Blender の起動を含む）。

### 低ポリの作り方と予算

![予算ごとの、高ポリからの距離（95 % 点と最大）と、薄い三角形の割合。QuadriFlow と Decimate、生き物と岩](docs/images/bench_lowpoly.png)

<sub>`scripts/bench_lowpoly.py` が出す [docs/bench/lowpoly.json](docs/bench/lowpoly.json)。QuadriFlow は形の検査を切って測りました。距離は高ポリの頂点（最大 6 万点の抽出）から低ポリの面まで。時間は別の Blender の処理と重なった区間があるので目安です。</sub>

- **形の近さは Decimate が上。** 95 % 点の距離は、どの予算でも Decimate が QuadriFlow の 2.5〜4.3 分の 1 でした（生き物 8,000 で 0.69 mm 対 2.68 mm、岩 8,000 で 1.47 mm 対 3.85 mm）。
- **面の均一さは QuadriFlow が上。** 薄い三角形の割合は QuadriFlow が 0〜2 %、Decimate が 4〜9 %。辺の長さの変動係数は 0.19〜0.29 対 0.28〜0.35 でした。陰影のむらや曲げたときのつぶれに効くのはこちらです。
- **QuadriFlow は細い突起を縮める。** 生き物では 2,000〜8,000 の予算で角が短くなり、角の先から低ポリまでの距離が最大 147〜178 mm になりました（身長の 11〜14 %）。これが形の検査（身長の 2 %）を入れた理由で、既定では QuadriFlow を試し、崩れたときだけ Decimate に替えます。形を優先するなら `--no-quadriflow` です。

### 面ごとの正面投影との違い

上の比較図の 2 つのやり方で、各面の領域（面の UV の中心のテクセル）を比べると、面ごとの正面投影は表面積の **6.8 %** で違う領域を付けました。正面を向いた面では 1.6 %、背面を向いた面では 12.4 % です（生き物、8,000 三角形、4 領域）。正面投影の「正面の画像」には、テクセルごとに塗った結果を正面から描画したものを使ったので、正面の情報は同じです。違いは、縁が三角形の単位になることと、背面に正面が写ることから来ています。

### 元のプロジェクトでの記録

このライブラリは、画像から作った 3D キャラクターをゲームに入れたプロジェクトの工程を汎用にしたものです。そこでの記録（2026 年 11 月、生成したキャラクター。メッシュは同梱していません）：

- Hunyuan3D 2.1 の生の出力は約 30.8 万面。旧版の工程（6 mm の再メッシュ → 正面投影で色分け → 輪郭を守って削減）で、人型の体が 11,818 三角形（予算 12,000）、整形は 1 回 13 秒でした。
- 予算は、小型の怪物 9,000〜10,000、人型 12,000、大型の怪物 14,000 三角形、マップは 2048 px で通しました。後工程は焼き付けを含めて 1 体数分です。
- 旧版の色分けは正面投影だったため、陣羽織の縁がギザギザになり、ベルトが消え、背面の色が取れませんでした。`gamify regions` の方式は、これを直すために作ったものです。
- 検査は人型向けの 19 項目で、すべて合格しました。待機中の接地足のずれ 0.013 mm/フレーム、床へのめり込み最大 2.83 mm、ループのつなぎ目 0 mm。同じ検査が、接地足の速さから走りを 7.18 m/s と測り、鎧の兵としては速すぎることを見つけています。この版の検査は、骨の名前と身長の表を設定に出して `gamify verify` にしました。

## 設計の判断と、試して捨てたもの

- **色分けを、正面投影から「焼いた位置に対する条件」に替えた。** 投影は面ごとに 1 色しか付けられず、背面の情報もありません。位置と法線をテクセルごとに焼いておけば、条件は 3D の中で評価でき、縁はテクセル単位になります。条件を宣言の形にしたのは、元の領域のスクリプトがキャラクターごとの定数（頭の半径、角の太さ、腰布の色のしきい値など）で埋まっていて、使い回せなかったからです。
- **QuadriFlow の前に、0.1 mm 未満の辺を溶接する。** ボクセル再メッシュの直後のメッシュでも、QuadriFlow は「多様体で向きがそろっていること」を求めて止まりました。非多様体の辺も頂点も 0 でしたが、Blender の検査は辺の両端の座標を 1e-4 の許容差で比べていて、長さ 0.1 mm 未満の辺が 27 本あるだけで弾かれます。重複頂点の溶接で通るようになりました。
- **QuadriFlow のあとに形の検査を入れた。** 上の実測のとおり、QuadriFlow は細い突起を縮めます。高ポリからの距離の 99.9 % 点が身長の 2 % を超えたら Decimate に替えます。2 % は、生き物で測った 2 つの値（QuadriFlow 11 %、Decimate 0.7 %）の間に置いた値です。
- **三角形化は bmesh で行う。** バックグラウンドの Blender で、QuadriFlow の直後に編集モードの三角形化の演算子を呼んでも、四角形のまま残りました（`FINISHED` は返る）。メッシュのデータを bmesh で直接三角形にしています。
- **法線を割らない。** 細部は法線マップに任せ、低ポリは全面を滑らかな陰影にします。輪郭線を外殻で描くシェーダで殻が閉じたままになるからです（元のプロジェクトの判断）。
- **被覆マスクを別に焼く。** 焼き付けの余白は隣の値を写すので、位置の焼き付けからは島の内外が分かりません。余白 0 で白を焼いて、島の内側だけを取ります。
- **焼き付けの既定は CPU。** 他の処理と共有している GPU で OptiX の焼き付けを試したところ、最初の 1 枚から 7 分進まなかったので止めました。CPU では 6 種で 27〜29 秒です。`--device auto` で GPU を使えます。
- **捨てたもの：UV の 2 回目の詰め直し。** Smart UV Project のあとに回転ありで詰め直す処理は、元のプロジェクトで 10 分を超えたので入れていません。
- **捨てたもの：参考画像の色からの領域の検出と、厚みによる角の検出。** 元のスクリプトは、正面の参考画像の色（淡い・低彩度など）から布の幅を測り、メッシュに光線を飛ばして薄い所を角として拾っていました。どちらもキャラクターと参考画像の画風に合わせた数値が要るので、`profile`（高さごとの半幅を自分で書く）と `capsule` に置き換えました。

## 範囲外

- **リグと動き。** 骨の当てはめ（`rig_*.py`）と種族ごとの代用体（`proxy.py`）は、人型の動き集の骨の名前と、キャラクターごとの体型の倍率表に強く結び付いていて、汎用の工程にできなかったので入れていません。検査（`gamify verify`）だけは、骨の名前を設定で渡す形で汎用にしました。
- **色のテクスチャ。** 焼くのは形の情報（法線、AO、曲率、位置、法線）だけです。生成器が付けた色を焼き直す機能はありません。
- **関節の輪。** 自動のリトポロジーは、ひじやひざに輪を置くことを保証しません（QuadriFlow を含む）。曲げて使うキャラクターの体は、素体を使うか手で整える必要があります。

## 制限と既知の課題

- QuadriFlow は予算に届かないことがあります（生き物では 8,000 の予算に 1 回目 6,606、目標を上げたやり直しで 7,326）。形の検査で Decimate に替わると、三角形の大きさはそろいません。
- 領域の座標は作業座標の絶対値です。形の違うアセットには別の定義が要ります。部位の位置（頭、手首など）を自動で見つける仕組みはありません。`relative` の高さと `facing` だけで書ける定義は、形が違っても使い回せます。
- 曲率は Cycles の pointiness なので、高ポリの細かいノイズをそのまま拾います（マップの図の 3 枚目）。
- AO の届く距離は設定していません（Blender の既定のまま。元のプロジェクトと同じ）。
- 試したのは Windows 11 と Blender 5.1.2 だけです。Linux と macOS では、Blender を探す処理以外は同じはずですが、確かめていません。CI は Blender の要らない部分（numpy の部分）だけを回します。
- Blender のテスト（`GENMESH_BLENDER=<path> pytest -m blender` か `pytest -m blender --blender=<path>`、約 1 分）は手元で回すものです。

## テストと図の作り直し

```bash
pip install -e ".[dev,figures]"
pytest                                             # numpy の部分（Blender のテストは飛ばす）
GENMESH_BLENDER=/path/to/blender pytest -m blender # デモを全段に通す（約 1 分）
python scripts/make_figures.py                     # docs/images を作り直す（Blender の -b と matplotlib）
python scripts/bench_lowpoly.py                    # docs/bench/lowpoly.json を作り直す（約 20 分）
```

生成器の出力の扱いについての注意（Hunyuan3D を 10 GB の GPU で回す設定、ライセンスなど）は [docs/generators.md](docs/generators.md) にまとめました。

## ライセンス

MIT（[LICENSE](LICENSE)）。

| もの | ライセンス | 使い方 |
| --- | --- | --- |
| Blender（5.x） | GPL-3.0-or-later | 外部のプログラムとして呼ぶ。Blender の API を使うスクリプトは GPL と両立するライセンスであることが求められ、MIT は両立する |
| numpy | BSD-3-Clause | 依存 |
| PyYAML（任意） | MIT | YAML の領域定義 |
| matplotlib（図の生成だけ） | PSF 系（matplotlib License） | `scripts/make_figures.py` |
| pytest（開発だけ） | MIT | テスト |

モデルの重みもデータも同梱していません。図とテストの入力は、すべて Blender で手続きに作った形です。生成器（Hunyuan3D、Tripo など）の出力を使う場合は、その生成器の利用条件に従ってください。特に Hunyuan3D 2.1 の Community License は、EU・英国・韓国では出力物も使えないとしています（[docs/generators.md](docs/generators.md)）。
