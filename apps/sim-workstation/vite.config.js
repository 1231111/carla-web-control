// Bare Vite resolves .js first. Match the explicit npm, Windows and container
// entry points without hot-restarting a pre-migration .ts workstation.
export { default } from './vite.platform.config.ts'
