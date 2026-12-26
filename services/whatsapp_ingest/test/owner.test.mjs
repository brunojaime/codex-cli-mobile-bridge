import test from 'node:test'
import assert from 'node:assert/strict'
import { chmod, mkdtemp, readdir, readFile, rm, writeFile } from 'node:fs/promises'
import { spawnSync } from 'node:child_process'
import os from 'node:os'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

import { loadOwnerJid } from '../src/config.mjs'
import { InteractiveIntake } from '../src/interactive-intake.mjs'

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')

async function withDir(run) {
  const dir = await mkdtemp(path.join(os.tmpdir(), 'owner-'))
  try { await run(dir, path.join(dir, 'owner.json')) } finally { await rm(dir, { recursive: true, force: true }) }
}

test('el código del servicio no trae ningún número de WhatsApp escrito', async () => {
  const files = [...(await readdir(path.join(root, 'src'))).map((name) => path.join('src', name)),
    ...(await readdir(root)).filter((name) => /\.(mjs|py)$/.test(name))]
  const found = []
  for (const file of files) if (/\d{8,15}@s\.whatsapp\.net|['"]\+?549\d{10}['"]/.test(await readFile(path.join(root, file), 'utf8'))) found.push(file)
  assert.deepEqual(found, [])
})

test('el dueño sale del archivo privado', () => withDir(async (_dir, file) => {
  await writeFile(file, JSON.stringify({ version: 1, phone: '5491100000001' }), { mode: 0o600 })
  assert.equal(await loadOwnerJid(file), '5491100000001@s.whatsapp.net')
}))

test('sin archivo, con uno inválido o legible por otros no hay dueño, y el error no muestra el número', () => withDir(async (_dir, file) => {
  await assert.rejects(loadOwnerJid(file), /Falta el archivo privado/)
  for (const bad of ['5491100000001', '{"version":1,"phone":"+54 9 11 0000 0001"}', '{"version":1,"phone":5491100000001}', '{"phone":"5491100000001"}']) {
    await writeFile(file, bad, { mode: 0o600 })
    await assert.rejects(loadOwnerJid(file), (error) => /no es válido/.test(error.message) && !/0000 ?0001/.test(error.message))
  }
  await writeFile(file, JSON.stringify({ version: 1, phone: '5491100000001' }))
  await chmod(file, 0o644)
  await assert.rejects(loadOwnerJid(file), (error) => /otros usuarios/.test(error.message) && !/0000 ?0001/.test(error.message))
}))

test('el servicio no arranca sin el archivo y no toca nada más', () => withDir(async (dir) => {
  const run = spawnSync(process.execPath, [path.join(root, 'src/index.mjs')], {
    env: { PATH: process.env.PATH, HOME: dir, WHATSAPP_DATA_DIR: dir }, encoding: 'utf8', timeout: 20000,
  })
  assert.equal(run.status, 1)
  assert.match(run.stderr, /Falta el archivo privado del dueño/)
  assert.deepEqual(await readdir(dir), [])
}))

test('el chat directo exige un destinatario', () => {
  assert.throws(() => new InteractiveIntake({ dataDir: '/tmp' }), /destinatario autorizado/)
})
