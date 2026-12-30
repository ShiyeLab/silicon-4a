// Export registered, full-canvas plates from a trusted static HTML layout.
const { chromium } = require('playwright')
const { parseArgs } = require('node:util')
const { pathToFileURL } = require('node:url')
const fs = require('node:fs')
const path = require('node:path')

async function main() {
  const options = Object.fromEntries(['file', 'out', 'width', 'height', 'scale', 'channel']
    .map(key => [key, { type: 'string' }]))
  const { values: args } = parseArgs({ options })
  if (!args.file || !args.out) throw Error('Specify --file layout.html --out DIR')
  const width = Number(args.width ?? 960), height = Number(args.height ?? 540)
  const scale = Number(args.scale ?? 2)
  if (![width, height, scale].every(n => Number.isSafeInteger(n) && n > 0)) {
    throw Error('Expected positive integers for width, height and scale')
  }
  const file = pathToFileURL(fs.realpathSync(args.file))
  const browser = await chromium.launch({ channel: args.channel })
  try {
    const page = await browser.newPage({
      viewport: { width, height }, deviceScaleFactor: scale,
      offline: true, javaScriptEnabled: false, serviceWorkers: 'block'
    })
    const missing = new Set()
    page.on('requestfailed', request => {
      if (['font', 'image', 'stylesheet'].includes(request.resourceType())) missing.add(request.resourceType())
    })
    await page.goto(file.href)
    await page.evaluate(() => document.fonts.ready.then(() => true))
    if (missing.size) throw Error('Failed to load: ' + Array.from(missing).join(', '))
    const labels = await page.evaluate(() => {
      if (Array.from(document.fonts).some(font => font.status === 'error')) throw Error('Font unavailable')
      if (document.querySelector('[data-layer] [data-layer]')) throw Error('Nested data-layer elements')
      if (Array.from(document.images).some(img => !img.naturalWidth)) throw Error('Image unavailable')
      return Array.from(document.querySelectorAll('[data-layer]'), el => ({
        label: el.dataset.layer, style: el.getAttribute('style')
      }))
    })
    if (!labels.length) throw Error('Mark the background and each layer with data-layer')
    fs.mkdirSync(args.out, { recursive: true })
    const capture = async name => {
      const pixels = await page.screenshot({ omitBackground: true, animations: 'disabled' })
      fs.writeFileSync(path.join(args.out, name + '.png'), pixels, { flag: 'wx' })
    }
    await capture('reference')
    for (const [i, { label }] of labels.entries()) {
      // Keeping hidden elements in flow preserves the position of their siblings.
      await page.evaluate(({ active, layers }) => {
        const nodes = document.querySelectorAll('[data-layer]')
        nodes.forEach((el, j) => {
          if (layers[j].style == null) el.removeAttribute('style')
          else el.setAttribute('style', layers[j].style)
          if (j !== active) el.style.setProperty('opacity', '0', 'important')
        })
      }, { active: i, layers: labels })
      const id = String(i).padStart(3, '0')
      await capture(id)
      console.log(id, JSON.stringify(label))
    }
  } finally {
    await browser.close()
  }
}

main().catch(err => { console.error(err.message); process.exitCode = 1 })
