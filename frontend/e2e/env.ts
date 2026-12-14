import os from 'node:os'
import path from 'node:path'

export const UI_URL = 'http://localhost:5290'
export const SANDBOX_DIR = path.join(os.tmpdir(), 'htp_e2e')
/** Excel's owner file: its presence means "the tracker is open". */
export const LOCK_FILE = path.join(SANDBOX_DIR, 'Applications', '~$job_application_tracker.xlsx')
