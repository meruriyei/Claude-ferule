import type { EngineInterface, Register } from 'claude-code'

// The hooks deliver a crack of the whip at the next tool call. This wakes a session that is doing nothing.
const EVERY_MS = 700

let folder: string | undefined
let isLooking = false

async function look($: EngineInterface): Promise<void> {
  if (isLooking) return
  isLooking = true
  try {
    const session = await $.session.id()
    folder ??= (await $.process.hookEnv()).CLAUDE_PLUGIN_DATA
    if (!folder || !(await $.fs.exists(`${folder}/sessions/${session}/lash.json`))) return
    const own = `${folder}/python`     // written on Windows, where python3 may be missing
    const python = (await $.fs.exists(own)) ? (await $.fs.read(own)).trim() : 'python3'
    const { stdout } = await $.process.run([python, `${$.plugin.root}/scripts/ferule.py`, '--lash', session], {
      env: await $.process.hookEnv(),
    })
    if (stdout.trim()) void $.prompt.submit({ text: stdout.trim(), wait: false })
  } finally {
    isLooking = false
  }
}

export const register: Register = on => {
  on('session.start', ($, e, next) => {
    $.clock.every(EVERY_MS, () => {
      look($).catch((err: unknown) => $.ui.log(`the whip did not get through: ${String(err)}`))
    })

    return next(e)
  })
}
