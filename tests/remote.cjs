'use strict';
// Isolated smoke test. Run with node tests/remote.cjs and Playwright Chromium. No LAN access.
const fs = require('node:fs');
const assert = require('node:assert/strict');
const {chromium} = require('playwright');
const html = fs.readFileSync(require('node:path').resolve(__dirname,'../assets/remote.html'), 'utf8');
const origin = 'http://banmu.test';
const pin = '01234567';
const steps = [-500, -1000, -5000, 5000, 1000, 500];
const cmds = steps.map(ms => 'offset:' + ms);
const photo = process.env.BANMU_TEST_PREVIEW;

async function exercise(browser, width, height, automatic) {
  const tag = width + 'x' + height + (automatic ? ' direct' : ' manual');
  const page = await browser.newPage({
    viewport: {width, height}, isMobile: width < 600, hasTouch: width < 600,
    deviceScaleFactor: 1, serviceWorkers: 'block', locale: 'zh-CN', reducedMotion: 'reduce'
  });
  page.setDefaultTimeout(4500);
  const faults = [], actions = [];
  page.on('pageerror', e => faults.push(e.message));
  let offset = 2500, pos = 809000, panel = {};
  await page.route('**/*', async route => {
    const req = route.request();
    if (req.url() === origin + '/' && req.method() === 'GET') {
      return route.fulfill({contentType: 'text/html; charset=utf-8', body: html});
    }
    if (req.url() !== origin + '/control' || req.method() !== 'POST' ||
        req.headers()['x-pair'] !== pin) {
      faults.push('Unexpected request or mock authentication header');
      return route.abort();
    }
    const command = req.postData();
    if (command !== 'status') {
      actions.push(command);
      if (automatic && cmds.includes(command)) {
        offset += Number(command.slice(7));
      } else if (automatic && command==='choose:2' && panel.choices?.length===2) {
        panel = {...panel, choices: [], sync: '正在查找中文字幕'};
      } else if (!automatic && /^step:-?(500|1000|5000)$/.test(command)) {
        pos += Number(command.slice(5));
      } else {
        faults.push('Unexpected action ' + command);
        return route.fulfill({status: 400, json: {ok: false, message: 'Unexpected action'}});
      }
    }
    const status = {
      ok: true, message: '', loaded: true, playing: true,
      label: automatic ? '电视直连 SRT' : '示例字幕.srt',
      pos, end: 7599000, auto: automatic, direct: automatic, online: automatic, home: false
    };
    if (automatic) Object.assign(status, {
      sync: '字幕跟随中', provider: 'OpenSubtitles.com', speechState: 'idle',
      mediaPosMs: 806500, mediaDurationMs: 7650000, trackActive: true,
      canListen: true, listenId: 'a123456789abcdef', movieReview: 'unavailable',
      offsetMs: offset, timingSaved: true, paused: false, files: ['示例字幕.srt'], choices: []
    }, panel);
    return route.fulfill({json: status});
  });
  const checkWidth = async stage => {
    const metrics = await page.evaluate(() => [document.documentElement.scrollWidth, document.documentElement.clientWidth]);
    assert.ok(metrics[0] <= metrics[1], tag + ' horizontal overflow at ' + stage + ': ' + metrics);
  };
  const refresh = async data => {
    panel = data;
    // Trigger the same immediate poll as returning to the tab on a phone.
    await page.evaluate(() => document.dispatchEvent(new Event('visibilitychange')));
    await page.waitForFunction(sync => document.getElementById('sync').textContent===sync, data.sync);
  };
  const checkClock = async (position, duration, value, max) => {
    const actual = await page.evaluate(() => {
      const bar = document.getElementById('movieProgress');
      return [document.getElementById('moviePos').textContent, document.getElementById('movieEnd').textContent,
        bar.hidden, bar.value, bar.max];
    });
    assert.deepEqual(actual, [position, duration, !max, value || 0, max || 1], tag + ' movie clock');
  };
  const checkOffset = async ms => {
    await page.waitForFunction(ms => {
      const field = document.getElementById('offset');
      const parent = document.getElementById('nudge');
      const display = (field || parent).innerText.replace(/\s/g, '');
      const expected = Math.abs(ms) / 1000;
      const numbers = (display.match(/[0-9]+(?:\.[0-9]+)?/g) || []).map(Number);
      const dir=document.getElementById('direction').textContent;
      return numbers.includes(expected) && dir === (ms>0?'提前':ms<0?'延后':'');
    }, ms);
  };
  try {
    await page.goto(origin + '/');
    await checkWidth('login');
    await page.locator('#pin').fill(pin);
    await page.locator('#pair button[type="submit"]').click();
    await page.locator(automatic ? '#nudge' : '#manual').waitFor({state: 'visible'});
    await checkWidth('paired');
    if (automatic) {
      await checkOffset(2500);
      await checkClock('13:26','2:07:30',806500,7650000);
      assert.ok(await page.locator('#listen').count(), tag + ' missing secondary listen action');
      assert.ok(!await page.locator('#listen').isVisible(), tag + ' listen action must start collapsed');
      const actual = await page.locator('#nudge [data-cmd^="offset:"]').evaluateAll(nodes => nodes.map(n => n.dataset.cmd));
      assert.deepEqual(actual.sort(), [...cmds].sort(), tag + ' six adjustments');
      const box = await page.locator('#nudge').boundingBox();
      assert.ok(box && box.y+box.height<=height, tag + ' timing not fully visible');
      assert.ok((await page.locator('.adjust').boundingBox()).y >= box.y+box.height, tag+' adjustment order');
      if (photo && width === 390) {
        await page.evaluate(() => document.fonts.ready);
        await page.screenshot({path: photo, animations: 'disabled'});
      }
      let expected = 2500;
      for (const step of steps) {
        const command = 'offset:' + step;
        const btn = page.locator('#nudge [data-cmd="' + command + '"]');
        const bounds = await btn.boundingBox();
        assert.ok(bounds && bounds.width >= 44 && bounds.height >= 44, tag + ' touch target ' + command);
        const reply = page.waitForResponse(res => res.url() === origin + '/control' && res.request().postData() === command);
        await btn.click();
        const data = await (await reply).json();
        expected += step;
        assert.equal(data.offsetMs, expected, tag + ' mock state for ' + command);
        await checkOffset(expected);
        await checkClock('13:26','2:07:30',806500,7650000);
        await checkWidth(command);
      }
      assert.deepEqual(actions, cmds, tag + ' missing, duplicate or incorrect adjustment');
      assert.equal(offset, 2500);
      await page.locator('#listenCard summary').click();
      await page.locator('#listen').click();
      assert.ok(await page.locator('#words').isVisible());
      await page.locator('#words').fill('a few words');
      await page.locator('#listenCard summary').click();
      await page.waitForFunction(()=>document.getElementById('words').value==='');
      assert.deepEqual(actions, cmds, tag+' closing transcription must not submit anything');
      // Keep the old SRT, provider, offset and listening token in the mock.
      // Only the new film's genuine clock should survive a change of title.
      await refresh({sync:'请按片名和年份选择版本', mediaPosMs:0, mediaDurationMs:5400000,
        trackActive:false, choices:['示例 (2002)', '示例 (2025)']});
      await checkClock('00:00','1:30:00',0,5400000);
      assert.equal(await page.locator('#seconds').textContent(), '请选择影片版本');
      assert.equal(await page.locator('#current').textContent(), '尚未载入字幕');
      assert.equal(await page.locator('#timingNote').textContent(), '');
      assert.ok(await page.locator('#timingButtons button').first().isDisabled());
      assert.ok(await page.locator('#listen').isDisabled());
      await checkWidth('choosing');
      await page.evaluate(()=>window.scrollTo(0,0));
      const choices = page.locator('#choices button');
      const first = await choices.first().boundingBox();
      assert.ok(first && first.y>=0 && first.y+first.height<=height, tag+' selection must be visible');
      if (process.env.BANMU_CHOICES_PREVIEW && width === 390) {
        await page.screenshot({path:process.env.BANMU_CHOICES_PREVIEW, animations:'disabled'});
      }
      await choices.nth(1).click();
      await page.waitForFunction(()=>document.getElementById('sync').textContent==='正在查找中文字幕');
      assert.equal(await page.locator('#seconds').textContent(), '正在查找字幕');
      assert.equal(await choices.count(),0);
      assert.deepEqual(actions,[...cmds,'choose:2']);
      await refresh({sync:'请打开伴幕搜索或选择本地字幕', mediaPosMs:9000, mediaDurationMs:undefined,
        paused:true, trackActive:undefined, loaded:false});
      await checkClock('00:09','--:--');
      assert.equal(await page.locator('#mediaState').textContent(), '已暂停');
      assert.equal(await page.locator('#seconds').textContent(), '请选择或搜索字幕');
      await refresh({sync:'快进后暂停', mediaPosMs:3932000, paused:true, loaded:false});
      await checkClock('1:05:32','2:07:30',3932000,7650000);
      await checkOffset(2500);
      await refresh({sync:'回看', mediaPosMs:7000});
      await checkClock('00:07','2:07:30',7000,7650000);
      await refresh({sync:'等待本片进度恢复', mediaPosMs:undefined});
      await checkClock('--:--','--:--');
      assert.equal(await page.locator('#current').textContent(), '尚未载入字幕');
      assert.ok(await page.locator('#timingButtons button').first().isDisabled());
      await refresh({sync:'正在连接 Apple TV', online:false});
      await checkClock('--:--','--:--');
      assert.equal(await page.locator('#seconds').textContent(), '等待连接');
      await refresh({sync:'Mac 自动跟随', direct:false, offsetMs:undefined});
      await checkClock('13:29','2:06:39',809000,7599000);
      assert.equal(await page.locator('#seconds').textContent(), '按对白调整');
      assert.ok(await page.locator('#timingButtons button').first().isEnabled());
    } else {
      assert.ok(!await page.locator('#follow').isVisible(), tag + ' automatic panel unexpectedly visible');
      assert.equal(await page.locator('#nudge [data-cmd^="step:"]').count(),6);
      const advance = page.locator('[data-cmd="step:1000"]:visible');
      if (await advance.count()) {
        await advance.first().click();
        await page.waitForFunction(() => document.getElementById('pos').innerText.includes('13:30'));
        assert.deepEqual(actions, ['step:1000']);
      }
    }
    await page.locator('#disconnect').click();
    await page.locator('#login').waitFor({state: 'visible'});
    assert.equal(await page.locator('#pin').inputValue(), '');
    assert.deepEqual(faults, [], tag);
    console.log('PASS', tag, actions.length, 'commands', automatic ? 'and movie clocks' : '');
  } catch (error) {
    console.error('FAIL', tag, faults, await page.locator('#nudge').textContent({timeout: 200}).catch(() => ''));
    throw error;
  } finally {
    await page.close();
  }
}

(async () => {
  const browser = await chromium.launch({headless: true, args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND']});
  try {
    for (const [width, height] of [[390, 844], [320, 568], [430, 932], [1280, 800]])
      await exercise(browser, width, height, true);
    await exercise(browser, 390, 844, false);
    if (photo) console.log('Preview:', photo);
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
