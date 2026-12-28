"""Every picture type, for every brand."""
import numpy as np
import pytest
from studio import config, demo, facts, render


@pytest.mark.parametrize("cid", ["technology", "sports", "entertainment"])
def test_every_kind_of_picture_draws(cid):
    """One frame of every picture type for each brand, so a rarely used one cannot break unnoticed."""
    c, sc = config.creator(cid), demo.story()["answers"]["writer"]["scenes"][0]
    play = [{"label": "跑位", "value": "30,60>50,20,a"}, {"label": "", "value": "60,60>52,25,b"}, {"label": "传球", "value": "30,60>55,30,ball"}]
    for t in facts.VISUALS:
        items = play if t in render.SPORTS else [{"label": "主角", "value": "10,20,40,60"}, {"label": "窗", "value": "60,10,30,30"}] if t == "frame" else [{"label": "甲", "value": "10"}, {"label": "乙", "value": "4"}]
        spec = {"index": 1, "count": 8, "start": 0, "duration": 5.0, "frames": 150, "captions": [(.2, 4.5, "两个充电宝，容量一样。")], "hits": [.3, 1.2], "beats": [.6, 1.0, 1.4], "headline": "看这里", "narration": sc["narration"], "icon": sc["icon"],
                "visual": {"type": t, "value": "2.5 倍" if t == "stat" else "", "label": "说明", "items": items}, "theme": c["theme"], "accent": render.rgb(c["color"]), "creator": c["name"], "tagline": c["tagline"], "signature": c["signature"],
                "source_line": "来源：测试", "photo": None}
        im = render.Scene(spec).draw(4.0).convert("RGB")
        assert im.size == (1080, 1920), t
        px = np.asarray(im.crop((100, 300, 980, 1200)), dtype=np.int16)
        inked = int(((px.min(axis=2) > 200) | (np.abs(px - np.array(render.rgb(c["color"]))).max(axis=2) < 12)).sum())
        assert inked > 4000, (t, inked)
