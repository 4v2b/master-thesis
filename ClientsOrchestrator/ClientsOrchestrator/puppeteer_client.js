// Usage: node puppeteer_client.js <url> <locale> <mode>
//   idle           : load the page and wait
//   click          : plain puppeteer page.click() on the protocol targets
//   stealth-ghost  : puppeteer-extra stealth plugin + ghost-cursor (curved human-like mouse)
//
// npm i puppeteer puppeteer-extra puppeteer-extra-plugin-stealth ghost-cursor
// Check that these packages are still maintained before relying on them for the thesis.


const [url, locale, mode] = process.argv.slice(2);

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const rnd = (a, b) => a + Math.random() * (b - a);

(async () => {
  const ghost = mode === "stealth-ghost";

  let puppeteer = require("puppeteer");
  if (ghost) {
    puppeteer = require("puppeteer-extra");
    puppeteer.use(require("puppeteer-extra-plugin-stealth")());
  }

  const browser = await puppeteer.launch({ headless: true, args: [`--lang=${locale}`] });

  try {
    const page = await browser.newPage();
    await page.setExtraHTTPHeaders({
      "Accept-Language": `${locale},${locale.split("-")[0]};q=0.9`,
    });
    await page.goto(url, { waitUntil: "load", timeout: 30000 });

    if (mode === "idle") {
      await sleep(3000);
      return;
    }

    const cursor = ghost ? require("ghost-cursor").createCursor(page) : null;

    await sleep(ghost ? rnd(600, 1600) : 500);

    // Same protocol as the C# engines, randomised per run:
    // 0-2 TOC links, 3-5 sections (random order), 1-3 star clicks, then scroll.
    const randInt = (a, b) => Math.floor(rnd(a, b)); // integer in [a, b)
    const shuffled = [1, 2, 3, 4, 5].sort(() => Math.random() - 0.5);
    const targets = [];
    for (let k = randInt(0, 3); k > 0; k--) targets.push(`.toc li:nth-child(${randInt(1, 6)}) a`);
    for (const i of shuffled.slice(0, randInt(3, 6))) targets.push(`details:nth-of-type(${i}) > summary`);
    for (let k = randInt(1, 4); k > 0; k--) targets.push(`#rating .star:nth-of-type(${randInt(1, 6)})`);

    for (const selector of targets) {
      if (ghost) await cursor.click(selector);
      else await page.click(selector);
      await sleep(ghost ? rnd(250, 900) : 300);
    }

    if (ghost) {
      for (let k = 0; k < 5; k++) {
        await page.mouse.wheel({ deltaY: rnd(80, 220) });
        await sleep(rnd(80, 300));
      }
    } else {
      await page.mouse.wheel({ deltaY: 1500 });
    }

    await sleep(2500); // let a heartbeat carry the final counters
  } finally {
    await browser.close();
  }
})().catch((e) => {
  console.error(e);
  process.exit(1);
});