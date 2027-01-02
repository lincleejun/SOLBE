"""What can be set: the slider table, the built-in presets, scanners and stock notes. No code here reads files.

SCHEMA is the single source for the sliders in every client, the server-side clamp (looks.clamp) and what an
AI plan may set (ai.instruct). A new control is one line here plus its handling in solbe-film; a new develop
tool is one line in DEVELOP and nothing else, because its path is LightCraft's own (lab/engine.py)."""

SCANNERS = {'hs1800': 'Noritsu HS-1800', 'sp3000': 'Fujifilm SP-3000', 'flextight_x5': 'Flextight X5', 'drum': '滚筒扫描'}
CINE_PAPER, STILL_PAPER = 'kodak_2383', 'kodak_portra_endura'
# Fujifilm's Film Simulations, from its own F-Log2 LUTs (looks.catalog): a camera's look in place of a film stock. SIM_EV is the exposure
# that makes Apple's decode at the shot exposure match the camera's own JPEG: measured on 12 X-T5 RAFs (PROVIA, DR100), the best fit was
# +0.875 to +1.125 EV and the picture was then 2 to 2.7 dE2000 from the camera's, block by block.
SIM_EV = 1.0
SIMS = {'PROVIA': '标准，什么都合适', 'Velvia': '鲜艳，风光', 'ASTIA': '柔和，人像', 'CLASSIC-CHROME': '低饱和，纪实', 'CLASSIC-Neg.': '反差大，偏暖的街拍感',
        'REALA-ACE': '忠实，略硬', 'PRO-Neg.Std': '最柔，影棚人像', 'ETERNA': '电影感，平', 'ETERNA-BB': '漂白效果，低饱和高反差', 'ACROS': '黑白'}
NOTES = {  # my own one-line summary of how these stocks are usually described, not measured here
    'kodak_portra_400': '柔和、肤色友好，万用', 'kodak_portra_160': '细腻低反差，人像', 'kodak_portra_800': '弱光，暖一点',
    'kodak_portra_800_push1': 'Portra 800 增感一档', 'kodak_portra_800_push2': 'Portra 800 增感两档',
    'kodak_ektar_100': '浓郁、颗粒极细，风光', 'kodak_gold_200': '暖调，日常怀旧', 'kodak_ultramax_400': '高饱和，消费卷',
    'fujifilm_pro_400h': '清淡，偏青绿', 'fujifilm_c200': '清爽的消费卷', 'fujifilm_xtra_400': '偏绿的消费卷',
    'kodak_vision3_50d': '电影卷，日光，最细腻', 'kodak_vision3_250d': '电影卷，日光', 'kodak_vision3_200t': '电影卷，灯光型，偏冷',
    'kodak_vision3_500t': '电影卷，夜景', 'kodak_verita_200d': '电影卷，日光',
    'fujifilm_velvia_100': '反转片，浓艳，风光', 'fujifilm_provia_100f': '反转片，中性', 'kodak_ektachrome_100': '反转片，清冷干净',
    'kodak_kodachrome_64': '反转片，经典暖红',
}
# One table drives the sliders, the server-side clamp and what an AI plan may set.
# path: "ev" and "mm" are look keys; "wb.*" and "raw.*" go to the RAW decoder; anything else is a solbe-film params path.
# when: print = only when printing on paper, scan = only when scanning the film.
SCHEMA = [
    ('拍摄', [
        dict(path='ev', label='曝光', min=-3, max=3, step=0.05, default=0),
        dict(path='wb.temp', label='色温偏移（+ 暖，仅 RAW）', min=-3000, max=3000, step=50, default=0),
        dict(path='wb.tint', label='色调偏移（+ 洋红，仅 RAW）', min=-60, max=60, step=1, default=0),
        dict(path='raw.saturation', label='进片前饱和度', min=0, max=2, step=0.02, default=1),
        dict(path='raw.vibrance', label='进片前自然饱和度', min=-1, max=1, step=0.02, default=0),
        # no fixed default: looks.auto() gives each RAW its own by ISO; above 0.6 luminance smears feathers
        dict(path='raw.colorNoiseReduction', label='彩色降噪（仅 RAW）', min=0, max=1, step=0.02),
        dict(path='raw.luminanceNoiseReduction', label='亮度降噪（仅 RAW，高了细节会糊）', min=0, max=0.6, step=0.02),
        dict(path='camera.diffusion_filter.active', label='柔焦滤镜', kind='bool'),
        dict(path='camera.diffusion_filter.filter_family', label='柔焦类型', kind='choice',
             options=[['black_pro_mist', 'Black Pro-Mist'], ['pro_mist', 'Pro-Mist'], ['glimmerglass', 'Glimmerglass'], ['cinebloom', 'CineBloom']]),
        dict(path='camera.diffusion_filter.strength', label='柔焦强度', min=0, max=2, step=0.02),
        dict(path='camera.diffusion_filter.halo_warmth', label='柔焦光晕冷暖', min=-1.5, max=1.5, step=0.02),
        dict(path='camera.lens_blur_um', label='镜头柔化（µm）', min=0, max=30, step=0.5),
    ]),
    ('胶片', [
        dict(path='film_render.density_curve_gamma', label='胶片反差', min=0.6, max=1.6, step=0.01),
        dict(path='film_render.dir_couplers.amount', label='耦合剂（饱和与锐度）', min=0, max=1.5, step=0.01),
        dict(path='film_render.grain.active', label='颗粒', kind='bool'),
        dict(path='film_render.grain.agx_particle_area_um2', label='颗粒大小', min=0.01, max=2, step=0.01),
        dict(path='mm', label='片幅（大 = 颗粒细）', kind='choice', default=35,
             options=[[35, '135'], [60, '645'], [70, '6×7'], [127, '4×5']]),
        dict(path='film_render.halation.active', label='光晕', kind='bool'),
        dict(path='film_render.halation.halation_amount', label='光晕强度', min=0, max=3, step=0.02),
        dict(path='film_render.halation.halation_spatial_scale', label='光晕范围', min=0.1, max=3, step=0.02),
        dict(path='film_render.halation.scatter_amount', label='乳剂散射', min=0, max=2, step=0.02),
        dict(path='film_render.halation.boost_ev', label='高光增亮（EV）', min=0, max=4, step=0.05),
        dict(path='settings.apply_hanatos2025_adaptation_surface', label='Adaptation Surface（开了深蓝天空偏紫）', kind='bool'),
    ]),
    ('印相', [
        dict(path='enlarger.print_exposure', label='印相曝光（大 = 暗）', min=0.2, max=3, step=0.01, when='print'),
        dict(path='print_render.density_curves_morph.gamma_factor', label='相纸反差', min=0.4, max=2, step=0.01, when='print'),
        dict(path='enlarger.y_filter_shift', label='黄滤色（+ 偏蓝，− 偏黄）', min=-40, max=40, step=0.5, when='print'),
        dict(path='enlarger.m_filter_shift', label='洋红滤色（+ 偏绿，− 偏洋红）', min=-40, max=40, step=0.5, when='print'),
        dict(path='enlarger.preflash_exposure', label='预闪（压高光）', min=0, max=0.5, step=0.005, when='print'),
        dict(path='print_render.glare.percent', label='相纸眩光', min=0, max=0.3, step=0.005, when='print'),
    ]),
    ('扫描与锐化', [
        dict(path='scanner.tone_contrast', label='扫描反差', min=0, max=3, step=0.02, when='scan'),
        dict(path='scanner.white_level', label='白场', min=0.8, max=1.05, step=0.005, when='scan'),
        dict(path='scanner.black_level', label='黑场', min=0, max=0.15, step=0.002, when='scan'),
        dict(path='scanner.unsharp_mask_enabled', label='锐化', kind='bool'),
        dict(path='scanner.unsharp_mask_amount', label='锐化量', min=0, max=2, step=0.02),
        dict(path='scanner.unsharp_mask_sigma_um', label='锐化半径（µm）', min=0.5, max=20, step=0.5),
        dict(path='scanner.chroma_nr_enabled', label='彩色颗粒抑制', kind='bool', when='scan'),
        dict(path='scanner.chroma_nr_amount', label='抑制量', min=0, max=1, step=0.02, when='scan'),
    ]),
]
SCHEMA.append(('成片微调', [      # after the film, on the finished picture (solbe-film "finish")
    dict(path='finish.shadows', label='阴影（+ 提亮暗部）', min=-1, max=1, step=0.02, default=0),
    dict(path='finish.highlights', label='压高光', min=0, max=1, step=0.02, default=0),
    dict(path='finish.contrast', label='对比', min=0.5, max=1.5, step=0.01, default=1),
    dict(path='finish.saturation', label='饱和度', min=0, max=2, step=0.02, default=1),
    dict(path='finish.vibrance', label='自然饱和度', min=-1, max=1, step=0.02, default=0),
    dict(path='finish.bw', label='黑白', kind='bool', default=False),
    dict(path='finish.vignette', label='暗角', min=0, max=1, step=0.02, default=0),
    dict(path='finish.angle', label='拉直（度）', min=-15, max=15, step=0.1, default=0),
]))
# ---- version 2: the develop tools, done by LightCraft after stage 1 (Apple's decode, and the film when there is one).
# path is the key in LightCraft's own settings document and the value is in its units, so nothing is translated.
# kind 'curve' is a list of [x, y] points in 0...1 by rising x ([] = straight), at most 16, kept to 3 decimals; items with row and col are drawn as a grid.
def _s(path, label, lo=-100, hi=100, default=0, step=1, **kw): return dict(path=path, label=label, min=lo, max=hi, step=step, default=default, **kw)
COLOURS = [('red', '红', 0), ('orange', '橙', 30), ('yellow', '黄', 60), ('green', '绿', 120), ('aqua', '青', 180), ('blue', '蓝', 225), ('purple', '紫', 270), ('magenta', '洋红', 315)]      # LightCraft's band centres
DEVELOP = [
    ('光影', [
        _s('light.exposure', '曝光', -5, 5, step=0.05), _s('light.contrast', '对比度'), _s('light.highlights', '高光'), _s('light.shadows', '阴影'),
        _s('light.whites', '白色'), _s('light.blacks', '黑色'),
    ]),
    # one editor, a tab per item: ch is the tab's name, ink the line's colour, hist the histogram drawn behind (0, 1, 2 = red, green, blue; 3 = brightness)
    ('曲线', [dict(path=f'curve.{c}', label=f'{zh}曲线', kind='curve', default=[], ch=zh, ink=ink, hist=h) for c, zh, ink, h in
             (('master', '亮度', '#e8e3d9', 3), ('red', '红', '#e0605a', 0), ('green', '绿', '#62c46f', 1), ('blue', '蓝', '#5a8fe6', 2))]),
    ('颜色', [
        _s('color.vibrance', '自然饱和度'), _s('color.saturation', '饱和度'),
        dict(path='treatment', label='处理方式', kind='choice', default='color', options=[['color', '彩色'], ['bw', '黑白']]),
    ]),
    # row and col: a grid. deg: the colour's hue, for its chip and the slider's track; axis: what the slider moves
    ('混色 HSL', [_s(f'mixer.{c}.{k}', f'{zh} {col}', row=zh, col=col, deg=deg, axis=k) for c, zh, deg in COLOURS for k, col in (('hue', '色相'), ('sat', '饱和度'), ('lum', '明度'))]),
    ('黑白混合', [_s(f'bw_mix.{c}', f'{zh}（黑白里这种颜色的明暗）', deg=deg, axis='lum') for c, zh, deg in COLOURS]),
    # wheel: the zone's hue and saturation are one colour wheel
    ('颜色分级', [_s(f'grading.{z}.{k}', f'{zh} {col}', *r, row=zh, col=col, axis=k, wheel=True) for z, zh in (('shadows', '阴影'), ('midtones', '中间调'), ('highlights', '高光'))
              for k, col, r in (('hue', '色相', (0, 360)), ('sat', '饱和度', (0, 100)), ('lum', '明度', (-100, 100)))]
     + [_s('grading.balance', '平衡（+ 偏向高光）'), _s('grading.blending', '混合', 0, 100, 50)]),
    ('质感', [_s('effects.texture', '纹理'), _s('effects.clarity', '清晰度'), _s('effects.dehaze', '去朦胧')]),
    ('细节', [
        _s('detail.sharpen_amount', '锐化', 0, 150), _s('detail.sharpen_radius', '锐化半径', 0.5, 3, 1, 0.1), _s('detail.sharpen_masking', '锐化蒙版（只锐化边缘）', 0, 100),
        _s('detail.nr_luminance', '降噪（亮度）', 0, 100), _s('detail.nr_color', '降噪（彩色）', 0, 100),
    ]),
    ('暗角', [_s('vignette.amount', '暗角（− 压暗四周）'), _s('vignette.midpoint', '范围', 0, 100, 50), _s('vignette.feather', '羽化', 0, 100, 50)]),
]
for _, g in DEVELOP:
    for i in g: i['when'] = 'v2'
SCHEMA[-1:-1] = DEVELOP                       # before 成片微调, whose 拉直 both versions use
ITEMS = {i['path']: i for _, g in SCHEMA for i in g}
# when: print / scan = that route of a film; film = any film; v1 = only edits made before LightCraft; v2 = only the new ones.
for i in ITEMS.values():
    head = i['path'].split('.')[0]
    if 'when' not in i and (head in ('ev', 'mm', 'camera', 'film_render', 'settings', 'enlarger', 'print_render', 'scanner') or i['path'] in ('raw.saturation', 'raw.vibrance')): i['when'] = 'film'
    if head == 'finish' and i['path'] != 'finish.angle': i['when'] = 'v1'
ITEMS['ev']['label'] = '胶片曝光（进胶片之前）'          # light.exposure is 曝光; this one is the film's own
LOOK_KEYS = ('ev', 'mm')
NR = ('raw.colorNoiseReduction', 'raw.luminanceNoiseReduction')
# DxO PureRAW corrects lens distortion and leaves a black wedge at every edge of its DNG. Measured on 11 files: 9 to 20 px
# on 14 MP frames, 40 to 47 px on 33 MP ones.
# ponytail: one constant that covers those 11; measure the wedge per file at import if another lens needs more or 1% is too much
DXO_TRIM = 48
SURFACE = 'settings.apply_hanatos2025_adaptation_surface'
ANGLE = 'finish.angle'
# ---- masks: local adjustments (lab/masks.py). One table for the page's sliders, the clamp and what the AI may set.
# adjust: what a mask may change, LightCraft's own local adjustments in its units; each one is seen to move its part of a picture in the selftest.
# kinds: tool = which matte filmlab-matte makes for it, choke = how far its soft edge is pulled inside the outline (fraction of the long edge,
# the matte tool's defaults), algo = the method and its version, kept in the recipe.
def _a(key, label, lo=-100, hi=100, step=1): return dict(key=key, label=label, min=lo, max=hi, step=step)
MASKS = dict(
    adjust=[_a('exposure', '曝光', -4, 4, .05), _a('contrast', '对比度'), _a('highlights', '高光'), _a('shadows', '阴影'), _a('whites', '白色'), _a('blacks', '黑色'),
            _a('saturation', '饱和度'), _a('temp', '色温（+ 暖）'), _a('tint', '色调（+ 洋红）'), _a('texture', '纹理'), _a('clarity', '清晰度'), _a('dehaze', '去朦胧'),
            _a('sharpness', '锐化'), _a('noise', '降噪')],
    kinds=[dict(kind='subject', label='主体', tool='subject', choke=.0013, algo='vision-fg-2pass/1'),
           dict(kind='person', label='人物', tool='person', choke=.0006, algo='vision-person-2pass/1'),
           dict(kind='background', label='背景', tool='subject', choke=.0013, algo='vision-fg-2pass/1'),
           dict(kind='sky', label='天空', tool='sky', choke=0, algo='sky-topfill/1'),
           dict(kind='linear', label='线性渐变'), dict(kind='radial', label='径向'), dict(kind='luminance', label='亮度范围'),
           dict(kind='object', label='外部蒙版')],                # a matte file made elsewhere: the API only
    # the owner's rule (fineart-retouch, preference.md 三): the subject must not look pasted in
    exposure_note='接受过的成片里主体多在 +0.25 档，逆光、背景简单时到 +0.75。', cutout_stops=1)
MASK_ADJUST = {i['key']: (i['min'], i['max']) for i in MASKS['adjust']}
MASK_KINDS = MASKS['kinds']


# starting points shipped with the tool; my own recipes, to be judged by eye. The first three use no film.
S_CURVE = [[0, 0], [.2, .165], [.5, .5], [.8, .83], [1, .99]]
BUILTINS = [
    ('自然', dict(v=2, film=None)),
    ('成片基调', dict(v=2, film=None, p={'light.contrast': 6, 'light.shadows': 14, 'light.whites': 10, 'light.blacks': -10, 'color.vibrance': 4, 'curve.master': S_CURVE,
                                    'grading.shadows.hue': 215, 'grading.shadows.sat': 8, 'grading.highlights.hue': 42, 'grading.highlights.sat': 6})),
    ('黑白', dict(v=2, film=None, p={'treatment': 'bw', 'light.contrast': 22, 'light.whites': 24, 'light.blacks': -22, 'light.shadows': 15})),
    ('清透人像', dict(v=2, film='kodak_portra_160', ev=0.3, p={'light.shadows': 25, 'light.contrast': -5})),
    ('暖调日常', dict(v=2, film='kodak_gold_200', p={'wb.temp': 300})),
    ('浓郁风光', dict(v=2, film='kodak_ektar_100', p={'light.highlights': -20, 'scanner.unsharp_mask_enabled': True, 'scanner.unsharp_mask_amount': 0.6})),
    ('电影日光', dict(v=2, film='kodak_vision3_250d', p={'film_render.halation.halation_amount': 1.5})),
    ('夜色光晕', dict(v=2, film='kodak_vision3_500t', p={'film_render.halation.halation_amount': 2.2, 'film_render.halation.boost_ev': 1})),
    ('中性反转', dict(v=2, film='fujifilm_provia_100f')),
    ('细腻中画幅', dict(v=2, film='kodak_portra_400', mm=70, p={'scanner.unsharp_mask_enabled': True, 'scanner.unsharp_mask_amount': 0.5})),
    ('柔焦', dict(v=2, film='fujifilm_pro_400h', p={'camera.diffusion_filter.active': True, 'camera.diffusion_filter.strength': 0.8})),
    ('经典黑白', dict(v=2, film='kodak_portra_400', p={'treatment': 'bw', 'light.contrast': 15})),
    ('高调黑白', dict(v=2, film='kodak_portra_160', ev=0.5, p={'treatment': 'bw', 'light.shadows': 30})),
]
