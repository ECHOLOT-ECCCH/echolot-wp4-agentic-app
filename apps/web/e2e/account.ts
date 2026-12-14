/** The account the smoke tests sign in with; playwright.config.ts creates it when the API starts. */
export const E2E_USER = { email: 'e2e@example.org', password: 'e2e-password-not-secret' }

// the NeoWiki in memory the smoke check runs against (apps/server/tests/neowiki_fake.py) and its
// bot account (docs/PLAN.md M7.7)
export const NEOWIKI_URL = process.env.E2E_NEOWIKI_URL ?? 'http://127.0.0.1:8765'
export const NEOWIKI_BOT = { username: 'Tester@workbench', password: 'bot-password-for-tests' }
