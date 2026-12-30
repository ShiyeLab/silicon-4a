// Draw a frame by index so previews and partial renders use the same clock.
const { createCanvas, loadImage } = require('@napi-rs/canvas')
const { parseArgs } = require('node:util')
const { execFileSync } = require('node:child_process')
const fs = require('node:fs')
const path = require('node:path')

const tau = Math.PI * 2
const clamp = x => Math.min(1, Math.max(0, x))
function ease(start, end, t) {
  const x = clamp((t - start) / (end - start))
  return x * x * (3 - 2 * x)
}
function spring(t, frequency = 22, damping = 12) {
  if (t <= 0) return 0
  return 1 - Math.exp(-damping * t) * (Math.cos(frequency * t) +
    damping / frequency * Math.sin(frequency * t))
}
function random(seed) {
  return () => ((seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296)
}
const name = f => String(f).padStart(6, '0') + '.png'

function envelope(file, fps, frames) {
  const energy = new Float32Array(frames)
  if (!file) return energy
  const rate = 16000
  const pcm = execFileSync('ffmpeg', [
    '-nostdin', '-v', 'error', '-i', path.resolve(file), '-t', String(frames / fps),
    '-vn', '-ac', '1', '-ar', String(rate), '-f', 'f32le', 'pipe:1'
  ], { maxBuffer: Math.ceil(frames / fps + 1) * rate * 4 })
  for (let f = 0; f < frames; f++) {
    const start = Math.round(f * rate / fps)
    const end = Math.min(pcm.length / 4, Math.round((f + 1) * rate / fps))
    let power = 0
    for (let j = start; j < end; j++) power += pcm.readFloatLE(4 * j) ** 2
    const rms = Math.sqrt(power / Math.max(1, end - start))
    energy[f] = Math.max(rms, (energy[f - 1] || 0) * Math.exp(-10 / fps))
  }
  return energy
}

function orbit(c, shot, front) {
  const { t, level } = shot
  const rng = random(17)
  // The two halves of the same orbit pass behind and in front of the subject.
  for (let i = 0; i < 170; i++) {
    const spin = tau * (rng() + .56 * t + .32 * ease(.16, .68, t))
    const radius = 1.22 + .68 * rng() + level * .32
    const size = .002 + .007 * rng()
    const z = Math.sin(spin)
    if ((z > 0) !== front) continue
    c.globalAlpha = (.24 + .64 * (.5 + z * .5)) * (.68 + .32 * Math.cos(i + 7*t))
    c.fillStyle = i % 4 === 0 ? '#ffe1a0' : '#97faff'
    c.beginPath()
    c.arc(radius * Math.cos(spin), .37 * radius * z, size * (1 + .45*z), 0, tau)
    c.fill()
  }
  c.globalAlpha = 1
}

function draw(c, shot, foreground) {
  const { width, height, t, level } = shot
  const unit = Math.min(width, height) * .38
  c.save()
  c.translate(width / 2, height / 2)
  c.scale(unit, unit)
  const sky = c.createRadialGradient(-.5, -.48, 0, 0, 0, 2)
  sky.addColorStop(0, '#16445b')
  sky.addColorStop(.65, '#071a32')
  sky.addColorStop(1, '#030816')
  c.fillStyle = sky
  c.fillRect(-width / unit, -height / unit, 2 * width / unit, 2 * height / unit)
  c.rotate(-.24 + .16 * ease(.1, .9, t))
  orbit(c, shot, false)
  if (foreground) {
    c.save()
    c.resetTransform()
    c.drawImage(foreground, 0, 0)
    c.restore()
  } else {
    // Each vane has its own pivot and exposure, all sampled from one action.
    const count = 42
    for (let i = 0; i < count; i++) {
      const u = i / count
      const local = t - .27 * u
      const turn = spring(local)
      const settle = ease(.52, 1, t)
      c.save()
      c.rotate(tau * u + .92 * turn - .43 * settle)
      c.translate(.26 + .08 * Math.cos(tau * (u + t)) + .15 * level, 0)
      c.rotate(-.26 + .74 * turn - .28 * settle)
      const tint = c.createLinearGradient(0, 0, .65, 0)
      tint.addColorStop(0, '#104c68')
      tint.addColorStop(.68, i % 7 === 0 ? '#f29851' : '#21b6be')
      tint.addColorStop(1, i % 7 === 0 ? '#ffedbb' : '#b1fbf1')
      c.fillStyle = tint
      c.beginPath()
      c.roundRect(0, -.024, .37 + .26 * turn + .07 * Math.sin(tau*(3*u-t)), .048, .022)
      c.fill()
      c.restore()
    }
  }
  orbit(c, shot, true)
  c.restore()
}

// Reveal a second plate using the same frame index on both sides of the cut.
function wipe(c, plate, progress) {
  const { width, height } = plate
  const slant = width * .18
  const x = clamp(progress) * (width + slant)
  c.save()
  c.beginPath()
  c.moveTo(0, 0)
  c.lineTo(x, 0)
  c.lineTo(x - slant, height)
  c.lineTo(0, height)
  c.closePath()
  c.clip()
  c.drawImage(plate, 0, 0)
  c.restore()
}

async function main() {
  const keys = ['width', 'height', 'fps', 'frames', 'frame', 'audio', 'foreground', 'wipe', 'out']
  const options = Object.fromEntries(keys.map(k => [k, { type: 'string' }]))
  const { values: args } = parseArgs({ options })
  if (!args.out) throw Error('Specify --out DIR')
  const width = Number(args.width ?? 960), height = Number(args.height ?? 540)
  const fps = Number(args.fps ?? 24), frames = Number(args.frames ?? 72)
  if (![width, height, fps, frames].every(n => Number.isSafeInteger(n) && n > 0)) {
    throw Error('Expected positive integers for dimensions, fps and frames')
  }
  const start = Number(args.frame ?? 0)
  if (!Number.isInteger(start) || start < 0 || start >= frames) throw Error('Invalid --frame')
  const energy = envelope(args.audio, fps, frames)
  const canvas = createCanvas(width, height)
  const context = canvas.getContext('2d')
  async function plate(dir, i) {
    const img = await loadImage(fs.readFileSync(path.join(dir, name(i))))
    if (img.width !== width || img.height !== height) throw Error('Layer size mismatch: ' + name(i))
    return img
  }
  fs.mkdirSync(args.out, { recursive: true })
  for (let i = start; i < (args.frame == null ? frames : start+1); i++) {
    const out = path.join(args.out, name(i))
    const t = i / Math.max(1, frames - 1)
    const layer = args.foreground ? await plate(args.foreground, i) : null
    draw(context, { width, height, fps, frame: i, t, level: energy[i] }, layer)
    if (args.wipe && t > .36) wipe(context, await plate(args.wipe, i), ease(.36, .64, t))
    fs.writeFileSync(out, await canvas.encode('png'), { flag: 'wx' })
  }
}

module.exports = { ease, spring, random, envelope, draw, wipe }
if (require.main === module) main().catch(err => { console.error(err.message); process.exitCode = 1 })
