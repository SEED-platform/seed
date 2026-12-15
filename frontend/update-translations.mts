import fs from 'node:fs/promises'
import path from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'
import { LokaliseApi } from '@lokalise/node-api'
import AdmZip from 'adm-zip'
import ora from 'ora'

const projectId = '3537487659ca9b1dce98a7.36378626'
const branch = 'angular'

// Waits for a queued export to finish and returns its bundle URL
const waitForBundle = async (lokaliseApi: LokaliseApi, branchId: string, processId: string): Promise<string> => {
  for (let attempt = 0; attempt < 90; attempt++) {
    const { status, message, details } = await lokaliseApi.queuedProcesses().get(processId, { project_id: branchId })
    if (status === 'finished' && 'download_url' in details) return details.download_url
    if (status === 'failed' || status === 'cancelled') throw new Error(`Lokalise export ${status}: ${message}`)
    await sleep(2000)
  }
  throw new Error('Timed out waiting for the Lokalise export')
}

const spinner = ora({
  text: `Fetching translations for the '${branch}' branch...`,
  spinner: {
    frames: ['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'],
    interval: 80,
  },
}).start()

try {
  // Ignore certificate errors on networks with corporate proxies
  process.env.NODE_TLS_REJECT_UNAUTHORIZED = '0'

  // Loaded from the repository root's .env (see package.json), unless already set
  const apiKey = process.env.LOKALISE_TOKEN
  if (!apiKey) {
    throw new Error('Missing LOKALISE_TOKEN. Copy .env.example to .env in the repository root and set it')
  }
  const lokaliseApi = new LokaliseApi({
    apiKey,
    enableCompression: true,
  })

  // The branch is too big for Lokalise's synchronous export, so queue the export and wait for it
  const branchId = `${projectId}:${branch}`
  const { process_id } = await lokaliseApi.files().async_download(branchId, {
    add_newline_eof: true,
    format: 'json',
    indentation: '2sp',
    original_filenames: false,
  })
  const bundleUrl = await waitForBundle(lokaliseApi, branchId, process_id)

  const zipResponse = await fetch(bundleUrl)

  const i18nDir = 'public/i18n'
  const zip = new AdmZip(Buffer.from(await zipResponse.arrayBuffer()))
  const resolvedI18nDir = path.resolve(i18nDir)

  await Promise.all(
    zip
      .getEntries()
      .filter((entry) => !entry.isDirectory)
      .map(async (entry) => {
        // Strip the top-level directory the bundle wraps its files in (equivalent to `strip: 1`)
        const relativePath = entry.entryName.split('/').slice(1).join('/')
        if (!relativePath) return

        const destination = path.resolve(resolvedI18nDir, relativePath)
        if (!destination.startsWith(resolvedI18nDir + path.sep)) {
          throw new Error(`Refusing to extract entry outside of target directory: ${entry.entryName}`)
        }

        await fs.mkdir(path.dirname(destination), { recursive: true })
        await fs.writeFile(destination, entry.getData())
      }),
  )

  // Fix UTC modified timestamps
  const now = new Date()
  const files = await fs.readdir(i18nDir)
  await Promise.all(
    files.map(async (file) => {
      const filePath = path.join(i18nDir, file)
      await fs.utimes(filePath, now, now)
    }),
  )

  spinner.succeed('Translations updated')
} catch (err) {
  spinner.fail('Failed to update translations')
  console.error(err)
}
