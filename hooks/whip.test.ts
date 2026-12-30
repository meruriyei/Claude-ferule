import { expect, mock, test } from 'claude-code/testing'

const DATA = '/data'

for (const isWaiting of [true, false]) {
  test(isWaiting ? 'a lash wakes the session once' : 'no lash, nothing runs', async ($, on) => {
    const clock = mock.clock(on)
    const sent: unknown[] = []
    const ran: (readonly string[])[] = []
    let isThere = isWaiting
    on('session.id', () => ({ value: 's1' }))
    on('process.hookEnv', () => ({ value: { CLAUDE_PLUGIN_DATA: DATA } }))
    on('fs.exists', (_, e) => ({ value: isThere && e.path === `${DATA}/sessions/s1/lash.json` }))
    on('process.run', (_, e) => {
      ran.push(e.argv)
      isThere = false

      return { value: { exitCode: 0, stdout: 'check yourself\n', stderr: '' } }
    })
    on('prompt.submit', (_, e) => {
      sent.push([e.text, e.wait])

      return { text: e.text }
    })
    on('session.start', (_, e) => ({ cwd: e.cwd }))

    await $.session.start({ cwd: '/work', source: 'startup' })
    await clock.advance(3000)

    expect(ran.map(a => a.slice(-2))).toEqual(isWaiting ? [['--lash', 's1']] : [])
    expect(sent).toEqual(isWaiting ? [['check yourself', false]] : [])
  })
}
