// First step of `npm run dev`, `api` and `ui`: those serve the real applications on the user's own ports
// (8010 / 5180), so a coding agent is stopped here and pointed to the sandbox.
const agent = process.env.CLAUDECODE || process.env.CURSOR_AGENT
if (agent && !process.env.HTP_REAL_APP) {
  console.error('This starts the real app, on the real applications and the ports of the user\'s own running copy.\n'
    + 'Use `npm run sandbox` (throwaway data, fake providers, http://localhost:5280) instead.\n'
    + 'Only if the user asked for the real app: set HTP_REAL_APP=1.')
  process.exit(1)
}
