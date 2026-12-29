"""黄経とハウスを Swiss Ephemeris と照合し、D9の区画境界・姓名数・画面と出力を検証する。"""
import random
from pathlib import Path

import swisseph as swe
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent


def angular_diff(a, b):
    return abs((a - b + 180) % 360 - 180)


def check_angles(page):
    rng = random.Random(91227)
    sites = [(26.21, 127.68), (35.69, 139.69), (43.06, 141.35), (0, 0), (-35, -60)]
    first = swe.julday(1920, 1, 1, -9)
    last = swe.julday(2080, 12, 31, 15) - 1 / 1440
    dates = [first, last] + [rng.uniform(first, last) for _ in range(2998)]
    cases = [(jd, *sites[i % len(sites)]) for i, jd in enumerate(dates)]
    actual = page.evaluate("""cases => cases.map(([jd, lat, lon]) => ({
      asc: ascendant(jd, lat, lon), mc: midheaven(jd, lon), cusps: placidusHouses(jd, lat, lon),
      aya: ayanamsha(jd), moon: norm360(getMoonLon(jd) - ayanamsha(jd))
    }))""", cases)
    swe.set_sid_mode(swe.SIDM_LAHIRI)
    max_error = dict.fromkeys(("ASC", "MC", "12室", "Lahiri", "恒星月黄経"), 0)
    for (jd, lat, lon), row in zip(cases, actual):
        cusps, axes = swe.houses(jd, lat, lon, b"P")
        aya = swe.get_ayanamsa_ex_ut(jd, swe.FLG_MOSEPH)[1]
        moon = swe.calc_ut(jd, swe.MOON, swe.FLG_SIDEREAL | swe.FLG_MOSEPH)[0][0]
        errors = [angular_diff(row["asc"], axes[0]), angular_diff(row["mc"], axes[1]),
                  max(angular_diff(a, b) for a, b in zip(row["cusps"], cusps)),
                  abs(row["aya"] - aya), angular_diff(row["moon"], moon)]
        for k, e in zip(max_error, errors):
            max_error[k] = max(max_error[k], e)
    print("3000時刻・5地点（合計3000組）の最大差", "、".join(f"{k} {v:.6f}°" for k, v in max_error.items()))
    return max_error


def check_divisions(page):
    # 別式。活動宮は自宮、不動宮は第9宮、柔軟宮は第5宮から、9区画を順に割り当てる。
    angles, expected = [], []
    for i in range(108):
        for offset in (-0.0000001, 0, 0.0000001, 1.5):
            angles.append(i * 10 / 3 + offset)
            sector = (i - (offset < 0)) % 108
            sign, ninth = divmod(sector, 9)
            d9 = (sign + [0, 8, 4][sign % 3] + ninth) % 12
            expected.append({"nak": sector // 4, "pada": 1 + sector % 4, "d9": d9})
    actual = page.evaluate("angles => angles.map(jyotishDivision)", angles)
    for lon, value, want in zip(angles, actual, expected):
        assert value == want, (lon, value, want)
    cases = [("1920-01-01", "00:00"), ("1990-05-11", "12:30"), ("2080-12-31", "23:59")]
    planets = [swe.SUN, swe.MOON, swe.MERCURY, swe.VENUS, swe.MARS, swe.JUPITER, swe.SATURN, swe.MEAN_NODE]
    for date, time in cases:
        actual = page.evaluate("""([date, time]) => navamshaRows(calcPersonData(date, time, 'known', 'X', '東京都'))""", [date, time])
        y, m, d = map(int, date.split("-"))
        h, minute = map(int, time.split(":"))
        jd = swe.julday(y, m, d, h + minute/60 - 9)
        positions = [swe.calc_ut(jd, pid, swe.FLG_SIDEREAL | swe.FLG_MOSEPH)[0][0] for pid in planets]
        lat, lon = page.evaluate("Object.values({lat:BIRTHPLACES['東京都'].lat, lon:BIRTHPLACES['東京都'].lon})")
        asc = swe.houses_ex(jd, lat, lon, b"P", swe.FLG_SIDEREAL)[1][0]
        positions.extend([(positions[-1] + 180) % 360, asc])
        assert len(actual) == len(positions)
        for row, position in zip(actual, positions):
            assert row["d9"] == int((position * 9 % 360) / 30), (date, row, position)
            assert row["nak"] == int(position * 27 / 360) and row["pada"] == int(position * 108 / 360) % 4 + 1
    # 宿に入った瞬間の大運は全期間残る。40度は従来の剰余式だと残り約0年になっていた。
    dashas = page.evaluate("""() => Array.from({length: 27}, (_, i) => {
      const d = calcDasha(i * 40 / 3, 2000);
      return [d.nakshatraIdx, d.remainingYears, d.dashas.length, d.dashas.at(-1).endAge];
    })""")
    for i, (nak, years, count, end) in enumerate(dashas):
        assert (nak, years, count, end) == (i, [7, 20, 6, 10, 7, 18, 16, 19, 17][i % 9], 9, 120)
    print("D9・パダ432例と、大運が始まる27境界が一致")


def check_names(page):
    samples = ["Hana Mori", "Māy-A", "Ｏ’Ｎｅｉｌ", "RHYTHM", "AE", "KK", "KKAAAAAAA",
               "TARO山田", "--", ""]
    expected = [(7, 8, 8), (4, 2, 11), (1, 2, 8), (11, None, 11), (6, 6, None),
                (4, None, 4), (11, 7, 4), "invalid", "invalid", None]
    app = page.evaluate("""names => names.map(n => { try {
      const r = calcNameNumbers(n); return r && [r.expression, r.soul, r.personality];
    } catch { return "invalid"; } })""", samples)
    for name, result, want in zip(samples, app, expected):
        assert (tuple(result) if isinstance(result, list) else result) == want, (name, result, want)


def check_form(page):
    page.locator("#birthdate").fill("1990-05-11")
    page.locator("#more-input > summary").click()
    page.locator("#birth-name").fill("Hana Mori")
    page.locator("#birthtime").fill("12:30")
    page.locator("#birthplace").select_option("東京都")
    page.locator("button.cast").first.click()
    page.wait_for_function("!document.querySelector('#calc-overlay') && document.querySelector('#tab8 table tbody')")
    num = page.locator("#tab4").text_content()
    assert "11日生まれ → 11（マスターナンバー）" in num and "姓名数（全字）7" in num
    assert page.evaluate("navamshaRows(currentData).length") == 10
    assert "ラグナ" in page.locator("#tab8 table").last.text_content()
    prompt = page.evaluate("buildExportText()")
    assert "姓名数（全字）7" in prompt and "ナヴァムシャ（D9）" in prompt and "Hana Mori" not in prompt
    page.locator("#mode-compat-label").click()
    page.locator("#birthdate-b").fill("2000-01-01")
    page.locator("#birth-name-b").fill("AE")
    page.locator("button.cast").first.click()
    page.wait_for_function("!document.querySelector('#calc-overlay') && document.querySelector('#tab8').textContent.includes('お相手のナヴァムシャ')")
    assert page.evaluate("navamshaRows(dataB).length") == 9
    table = page.locator("#tab8 table").last
    assert "ラグナ" not in table.text_content() and "正午の仮値" in page.locator("#tab8").text_content()
    page.evaluate("setShichuDayBoundary('24', 1)")
    assert page.evaluate("dataB.nameNumbers.expression") == 6
    prompt = page.evaluate("buildCompatExportText()")
    assert "姓名数（全字）6" in prompt and prompt.count("ナヴァムシャ（D9）・パダ：") == 2
    assert page.evaluate("""() => {
      const withName = RSynth.answerKey(10), nums = dataB.nameNumbers;
      dataB.nameNumbers = null;
      const without = RSynth.answerKey(10);
      dataB.nameNumbers = nums;
      return withName !== without && RSynth.answerKey(10) === withName && !withName.includes('Hana Mori');
    }""")
    assert "Hana Mori" not in page.evaluate("JSON.stringify(localStorage)") and "Hana Mori" not in prompt
    assert page.evaluate("""['', '海外'].every(place =>
      !navamshaRows(calcPersonData('2000-01-01', '12:30', 'known', 'X', place)).some(p => p.name === 'ラグナ'))""")
    print("姓名の固定例・自分と相手の入力・流派切替・出生条件・鑑定出力が一致")


def check_result_views_and_copy(page):
    # Clipboard APIの受け口はこのテストページに限定し、端末のクリップボードには触れない。
    page.evaluate("""() => {
      window._quietRender = true;
      localStorage.setItem('ra_ai_privacy_acknowledged', '1');
      Object.defineProperty(navigator, 'clipboard', {configurable:true, value:{writeText:async t=>window.copiedText=t}});
    }""")
    views = [("self", True, True), ("self", False, False), ("compat", True, True),
             ("compat", True, False), ("compat", False, True), ("compat", False, False)]
    for mode, known_a, known_b in views:
        page.evaluate("""([mode, a, b]) => {
          const person = (date, known, name) => calcPersonData(date, known ? '13:20' : '',
            known ? 'known' : 'unknown', 'F', known ? '東京都' : '', calcNameNumbers(name));
          currentMode=mode; currentData=person('1990-05-11',a,'Hana Mori');
          dataB=mode==='compat' ? person('2000-01-01',b,'AE') : null;
          if (dataB) dataB.relType='friend';
          consultCategory='summary'; renderAll();
        }""", [mode, known_a, known_b])
        for i in [*range(9), 10]:
            page.evaluate("i => { setTab(i); window.copiedText = null; }", i)
            button = page.locator(f"#tab{i} .rs-ai-top button").first
            button.click()
            page.wait_for_function("typeof window.copiedText === 'string'")
            out = page.evaluate("i => [window.copiedText, RSynth.consultPrompt(i).text]", i)
            assert out[0] == out[1] and not any(x in out[0] for x in
                ("undefined", "NaN", "コピーする本文を確認", "AIに貼り付ける相談文", "描画でエラー"))
            if i < 9:
                assert "の計算値\n" in out[0]
            if mode == "compat" and i < 9:
                assert "あなた " in out[0] and "お相手 " in out[0] and "見る関係：友人" in out[0]
            if mode == "compat" and i in (2, 10) and not (known_a and known_b):
                assert "未判定" in out[0] and "お相手の夫妻宮:" not in out[0]
                if i == 10:
                    assert "9占術のうち8占術" in out[0]
        page.evaluate("RSynth.goConsult(10)")
        page.locator("#rs-consult-10").get_by_role("button", name="短く相談", exact=True).click()
        preview = page.locator("#rs-preview-10")
        preview.locator("summary").click()
        field = preview.locator("textarea")
        page.wait_for_function("document.querySelector('#rs-body-10').value.length > 0")
        page.locator("#rs-q-10").fill("今週の仕事で意識する点は？")
        page.wait_for_function("document.querySelector('#rs-body-10').value.includes('今週の仕事')")
        quick = field.input_value()
        page.locator("#rs-consult-10 .rs-consult-copy").click()
        assert quick == page.evaluate("window.copiedText") and 0 < len(quick) < 2500
        assert all(name in quick for name in page.evaluate("RSynth.SYS"))
        if mode == "compat":
            assert "見る関係：友人" in quick and ("9占術のうち9占術" if known_a and known_b else "9占術のうち8占術") in quick
        else:
            assert "姓名数（全字）7" in quick and "総合：" in quick
        print(f"  {mode} 時刻あり=({known_a},{known_b}) 10画面・コピー・短い相談文 {len(quick)}字")

    # 同じ質問の再編集、全部モード、ファイル保存、書き込み拒否／APIなしの手動コピー。
    page.evaluate("""() => {
      currentMode='self'; dataB=null; currentData=calcPersonData('1990-05-15','12:30','known','F','');
      renderAll(); RSynth.goConsult(10); RSynth.setAmount(10,1);
    }""")
    assert "タイプ判定に使っていません" in page.locator("#tab10 .rs-hero-input-note").inner_text()
    assert "出生地未選択・仮" in page.locator("#h-glyphs").inner_text()
    assert page.evaluate("""() => {
      const tj=RSynth.buildSynthesis(currentData).tj;
      return [tj.a1,tj.a2,tj.a3,tj.a4,tj.m1,tj.m2].every(a =>
        ![...a.plusEv,...a.minusEv].some(e => /ASC|ラグナ/.test(e.n)));
    }""")
    page.locator("#rs-preview-10 summary").click()
    page.wait_for_function("document.querySelector('#rs-body-10').value.includes('【13】')")
    full = page.locator("#rs-body-10").input_value()
    assert "コピーする本文を確認" not in full and "undefined" not in full
    with page.expect_download() as promise:
        page.locator("#rs-consult-10 .rs-consult-save").click()
    assert Path(promise.value.path()).read_text() == full
    for rejection in ("{writeText:() => Promise.reject(new Error('denied'))}", "undefined"):
        page.evaluate("Object.defineProperty(navigator, 'clipboard', {configurable:true, value:" + rejection + "})")
        page.locator("#rs-consult-10 .rs-consult-copy").click()
        page.wait_for_function("""() => { const t=document.querySelector('#rs-body-10');
          return document.activeElement===t && t.selectionStart===0 && t.selectionEnd===t.value.length; }""")
        assert page.locator("#rs-body-10").input_value() == full
        page.locator("#rs-consult-10 .rs-consult-copy").focus()
    print("  全文プレビュー・保存ファイル・手動コピーの本文が一致")


def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", args=["--mute-audio"])
        page = browser.new_page()
        page.route("http**://**/*", lambda route: route.abort())
        page.goto((HERE / "index.html").as_uri())
        page.wait_for_function("typeof EPH !== 'undefined'")
        errors = check_angles(page)
        limits = {"ASC": 5/3600, "MC": 5/3600, "12室": 5/3600, "Lahiri": 1/3600, "恒星月黄経": 0.004}
        for k, v in errors.items():
            assert v < limits[k], (k, v)
        check_divisions(page)
        check_names(page)
        check_form(page)
        check_result_views_and_copy(page)
        missing = browser.new_page()
        missing.route("http**://**/*", lambda route: route.abort())
        missing.route("**/lunar-data.js*", lambda route: route.abort())
        missing.goto((HERE / "index.html").as_uri())
        missing.locator("#birthdate").fill("1990-05-11")
        dialogs = []
        def capture(dialog):
            dialogs.append(dialog.message)
            dialog.dismiss()
        missing.on("dialog", capture)
        missing.locator("button.cast").first.click()
        assert len(dialogs) == 1 and "旧暦の月表" in dialogs[0]
        assert missing.evaluate("currentData === null")
        print("旧暦の月表を取得できない場合に別方式の命盤を生成しないことを確認")
        browser.close()


if __name__ == "__main__":
    main()
