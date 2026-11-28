#!/usr/bin/env python3
"""Apply the keyboard-color patch from the smali diff without overwriting version-specific classes."""
from __future__ import annotations
import argparse, re, shutil, sys
from pathlib import Path

REL = Path('com/miui/inputmethod/InputMethodBottomManager.smali')
SAMPLER_REL = Path('com/miui/inputmethod/BottomColorSampler.smali')
SAMPLER = '''.class public final Lcom/miui/inputmethod/BottomColorSampler;
.super Ljava/lang/Object;

# interfaces
.implements Ljava/lang/Runnable;

.method public constructor <init>()V
    .registers 1
    invoke-direct {p0}, Ljava/lang/Object;-><init>()V
    return-void
.end method

.method public run()V
    .registers 1
    invoke-static {}, Lcom/miui/inputmethod/InputMethodBottomManager;->applySampledColor()V
    return-void
.end method
'''

def locate(root: Path, rel: Path) -> Path:
    hits = [p for p in root.rglob(rel.name) if p.is_file() and p.as_posix().endswith(rel.as_posix())]
    if len(hits) != 1:
        raise ValueError(f'exactly one {rel} is required, found {len(hits)}')
    return hits[0]

def methods(text: str):
    return list(re.finditer(r'(?ms)^\.method\b.*?^\.end method\s*', text))

def get_method(text: str, name: str):
    for m in methods(text):
        if re.search(r'\.method\b[^\n]*\b' + re.escape(name) + r'\(', m.group()):
            return m
    raise ValueError(f'method {name} not found')

def replace_color_call(text: str, rid: str) -> tuple[str, int]:
    """Replace within each method; never let the regex cross .end method."""
    pat = re.compile(
        r"(?ms)^(?P<i>\s*)invoke-virtual \{(?P<c>[^}]+)\}, "
        r"Landroid/content/Context;->getResources\(\)Landroid/content/res/Resources;"
        r".*?^\s*move-result-object (?P<r>[vp]\d+)"
        r"\s+^\s*const (?P<q>[vp]\d+), " + re.escape(rid) +
        r"\s+^\s*invoke-virtual \{(?P=r), (?P=q)\}, "
        r"Landroid/content/res/Resources;->getColor\(I\)I"
        r"\s+^\s*move-result (?P<o>[vp]\d+)")
    total = 0
    out = []
    last = 0
    for mm in methods(text):
        out.append(text[last:mm.start()])
        block = mm.group()
        block, n = pat.subn(
            lambda m: f"{m.group('i')}invoke-static {{{m.group('c')}}}, "
                      "Lcom/miui/inputmethod/InputMethodBottomManager;->"
                      "getBottomColor(Landroid/content/Context;)I\n"
                      f"{m.group('i')}move-result {m.group('o')}",
            block, count=1)
        total += n
        out.append(block)
        last = mm.end()
    out.append(text[last:])
    return ''.join(out), total

def find_background_resource(method_text: str) -> str:
    """Get the color ID used by setBackgroundColor in the target method."""
    m = re.search(
        r"const [vp]\d+, (0x[0-9a-fA-F]+)"
        r"(?:(?!^\s*const ).)*?"
        r"^\s*invoke-virtual \{[^}]+\}, Landroid/view/View;->setBackgroundColor\(I\)V",
        method_text, re.M | re.S)
    if not m:
        raise ValueError('setBackgroundColor resource not found in addMiuiBottomViewInner')
    return m.group(1)

def helper_methods(rid: str) -> str:
    return f'''
.method public static applySampledColor()V
    .registers 8
    sget-object v0, Lcom/miui/inputmethod/InputMethodBottomManager;->sBottomViewHelper:Lcom/miui/inputmethod/InputMethodBottomManager$BottomViewHelper;
    if-eqz v0, :pc_end
    sget-object v1, Lcom/miui/inputmethod/InputMethodBottomManager;->sBottomView:Landroid/widget/RelativeLayout;
    if-eqz v1, :pc_end
    sget-object v2, Lcom/miui/inputmethod/InputMethodBottomManager;->mContext:Landroid/content/Context;
    if-eqz v2, :pc_end
    iget-object v0, v0, Lcom/miui/inputmethod/InputMethodBottomManager$BottomViewHelper;->mInputFrame:Landroid/view/ViewGroup;
    if-eqz v0, :pc_end
    invoke-static {{v0}}, Lcom/miui/inputmethod/InputMethodBottomManager;->sampleKeyboardColor(Landroid/view/View;)I
    move-result v3
    if-eqz v3, :pc_end
    sget v4, Lcom/miui/inputmethod/InputMethodBottomManager;->currentBottomViewColor:I
    if-eq v3, v4, :pc_end
    invoke-static {{v3}}, Landroid/graphics/Color;->luminance(I)F
    move-result v4
    const/high16 v5, 0x3f000000
    const/4 v6, 0x0
    cmpg-float v4, v4, v5
    if-gez v4, :pc_light
    const/4 v6, 0x1
    :pc_light
    invoke-virtual {{v2}}, Landroid/content/Context;->getResources()Landroid/content/res/Resources;
    move-result-object v4
    invoke-virtual {{v4}}, Landroid/content/res/Resources;->getConfiguration()Landroid/content/res/Configuration;
    move-result-object v4
    iget v4, v4, Landroid/content/res/Configuration;->uiMode:I
    and-int/lit8 v4, v4, 0x30
    const/16 v5, 0x20
    const/4 v7, 0x0
    if-ne v4, v5, :pc_cfg
    const/4 v7, 0x1
    :pc_cfg
    if-ne v6, v7, :pc_fallback
    sget v4, Lcom/miui/inputmethod/InputMethodBottomManager;->sDefIconColorUnpressed:I
    sget v5, Lcom/miui/inputmethod/InputMethodBottomManager;->sDefIconColorPressed:I
    goto :pc_set
    :pc_fallback
    if-eqz v6, :pc_dark
    const v4, -0x19191a
    const v5, -0x1
    goto :pc_set
    :pc_dark
    const v4, -0xbbb8ba
    const v5, -0x1000000
    :pc_set
    const/4 v6, 0x1
    invoke-static {{v6, v3, v4, v5}}, Lcom/miui/inputmethod/InputMethodBottomManager;->setBottomColor(ZIII)V
    :pc_end
    return-void
.end method

.method public static getBottomColor(Landroid/content/Context;)I
    .registers 7
    invoke-virtual {{p0}}, Landroid/content/Context;->getResources()Landroid/content/res/Resources;
    move-result-object v0
    const v1, {rid}
    invoke-virtual {{v0, v1}}, Landroid/content/res/Resources;->getColor(I)I
    move-result v1
    :try_start_pc
    invoke-virtual {{v0}}, Landroid/content/res/Resources;->getConfiguration()Landroid/content/res/Configuration;
    move-result-object v2
    iget v2, v2, Landroid/content/res/Configuration;->uiMode:I
    and-int/lit8 v2, v2, 0x30
    const/16 v3, 0x20
    const-string v4, "ime_bottom_color"
    if-ne v2, v3, :pc_day
    const-string v4, "ime_bottom_color_night"
    :pc_day
    invoke-virtual {{p0}}, Landroid/content/Context;->getContentResolver()Landroid/content/ContentResolver;
    move-result-object v2
    invoke-static {{v2, v4}}, Landroid/provider/Settings$System;->getString(Landroid/content/ContentResolver;Ljava/lang/String;)Ljava/lang/String;
    move-result-object v2
    if-eqz v2, :pc_done
    const-string v3, "@"
    invoke-virtual {{v2, v3}}, Ljava/lang/String;->startsWith(Ljava/lang/String;)Z
    move-result v3
    if-eqz v3, :pc_parse
    const/4 v3, 0x1
    invoke-virtual {{v2, v3}}, Ljava/lang/String;->substring(I)Ljava/lang/String;
    move-result-object v2
    const-string v3, "color"
    const-string v4, "android"
    invoke-virtual {{v0, v2, v3, v4}}, Landroid/content/res/Resources;->getIdentifier(Ljava/lang/String;Ljava/lang/String;Ljava/lang/String;)I
    move-result v2
    if-eqz v2, :pc_done
    invoke-virtual {{v0, v2}}, Landroid/content/res/Resources;->getColor(I)I
    move-result v1
    goto :pc_done
    :pc_parse
    invoke-static {{v2}}, Landroid/graphics/Color;->parseColor(Ljava/lang/String;)I
    move-result v1
    :try_end_pc
    .catch Ljava/lang/Exception; {{:try_start_pc .. :try_end_pc}} :pc_catch
    :pc_done
    return v1
    :pc_catch
    goto :pc_done
.end method

.method private static sampleKeyboardColor(Landroid/view/View;)I
    .registers 7
    invoke-virtual {{p0}}, Landroid/view/View;->getWidth()I
    move-result v0
    invoke-virtual {{p0}}, Landroid/view/View;->getHeight()I
    move-result v1
    if-lez v0, :pc_empty
    if-lez v1, :pc_empty
    const/4 v2, 0x1
    sget-object v3, Landroid/graphics/Bitmap$Config;->ARGB_8888:Landroid/graphics/Bitmap$Config;
    invoke-static {{v2, v2, v3}}, Landroid/graphics/Bitmap;->createBitmap(IILandroid/graphics/Bitmap$Config;)Landroid/graphics/Bitmap;
    move-result-object v3
    new-instance v4, Landroid/graphics/Canvas;
    invoke-direct {{v4, v3}}, Landroid/graphics/Canvas;-><init>(Landroid/graphics/Bitmap;)V
    div-int/lit8 v0, v0, 0x2
    neg-int v0, v0
    int-to-float v0, v0
    add-int/lit8 v1, v1, -0x2
    neg-int v1, v1
    int-to-float v1, v1
    :try_start_pc2
    invoke-virtual {{v4, v0, v1}}, Landroid/graphics/Canvas;->translate(FF)V
    invoke-virtual {{p0, v4}}, Landroid/view/View;->draw(Landroid/graphics/Canvas;)V
    :try_end_pc2
    .catch Ljava/lang/Throwable; {{:try_start_pc2 .. :try_end_pc2}} :pc_catch2
    const/4 v5, 0x0
    invoke-virtual {{v3, v5, v5}}, Landroid/graphics/Bitmap;->getPixel(II)I
    move-result v0
    invoke-virtual {{v3}}, Landroid/graphics/Bitmap;->recycle()V
    ushr-int/lit8 v1, v0, 0x18
    const/16 v2, 0xff
    if-ne v1, v2, :pc_empty
    return v0
    :pc_catch2
    move-exception v0
    invoke-virtual {{v3}}, Landroid/graphics/Bitmap;->recycle()V
    :pc_empty
    const/4 v0, 0x0
    return v0
.end method
'''

def patch(decoded: Path, backup: bool):
    cls = locate(decoded, REL)
    text = cls.read_text()
    if 'applySampledColor()V' in text or locate_sampler_exists(cls):
        raise ValueError('APK already contains the patch or helper class; stopping to prevent duplicate patching')
    if 'setBottomColor(ZIII)V' not in text or 'sBottomViewHelper' not in text:
        raise ValueError('APK does not contain the required patch anchors')
    # Background-color ID: use the resource passed to setBackgroundColor for the bottom view.
    inner_text = get_method(text, 'addMiuiBottomViewInner').group(0)
    rid = find_background_resource(inner_text)
    # Replace only the matching getResources/getColor sequence; the original patch may be in a different method depending on the disassembler.
    text, changed = replace_color_call(text, rid)
    if changed < 1:
        raise ValueError('could not replace the background-color getColor call')
    # Insert the two postDelayed schedules after the apply call in onWindowShown.
    m = get_method(text, 'onWindowShown'); block = m.group()
    reg = re.search(r'(?m)^(?P<indent>\s*)\.(?P<kind>registers|locals)\s+(?P<n>\d+)', block)
    if not reg: raise ValueError('onWindowShown has no registers/locals directive')
    old_n = int(reg.group('n'))
    if old_n < 6:
        start = m.start() + reg.start('n'); end = m.start() + reg.end('n')
        text = text[:start] + '6' + text[end:]
        m = get_method(text, 'onWindowShown'); block = m.group()
        reg = re.search(r'(?m)^(?P<indent>\s*)\.(?P<kind>registers|locals)\s+(?P<n>\d+)', block)
    inj = '''\n    invoke-static {}, Lcom/miui/inputmethod/InputMethodBottomManager;->applySampledColor()V\n    sget-object v0, Lcom/miui/inputmethod/InputMethodBottomManager;->sBottomView:Landroid/widget/RelativeLayout;\n    if-eqz v0, :pc_sched_end\n    new-instance v1, Lcom/miui/inputmethod/BottomColorSampler;\n    invoke-direct {v1}, Lcom/miui/inputmethod/BottomColorSampler;-><init>()V\n    const-wide/16 v2, 0x96\n    invoke-virtual {v0, v1, v2, v3}, Landroid/view/View;->postDelayed(Ljava/lang/Runnable;J)Z\n    new-instance v1, Lcom/miui/inputmethod/BottomColorSampler;\n    invoke-direct {v1}, Lcom/miui/inputmethod/BottomColorSampler;-><init>()V\n    const-wide/16 v2, 0x1f4\n    invoke-virtual {v0, v1, v2, v3}, Landroid/view/View;->postDelayed(Ljava/lang/Runnable;J)Z\n    :pc_sched_end\n'''
    pos = m.start() + reg.end()
    text = text[:pos] + inj + text[pos:]
    text += helper_methods(rid)
    sampler = cls.parent / SAMPLER_REL.name
    if sampler.exists(): raise ValueError(f'{sampler} already exists')
    if backup: shutil.copy2(cls, cls.with_suffix('.smali.bak'))
    cls.write_text(text)
    sampler.write_text(SAMPLER)
    print(f'PASS: {cls}; resource={rid}; replaced {changed} call(s); added 3 methods and 2 schedules')

def locate_sampler_exists(cls): return (cls.parent / SAMPLER_REL.name).exists()

def main():
    ap=argparse.ArgumentParser(); ap.add_argument('decoded_dir', type=Path); ap.add_argument('--no-backup', action='store_true'); a=ap.parse_args()
    try: patch(a.decoded_dir, not a.no_backup)
    except (OSError, ValueError, RuntimeError) as e: print('ERROR:', e, file=sys.stderr); return 1
    return 0
if __name__ == '__main__': raise SystemExit(main())
