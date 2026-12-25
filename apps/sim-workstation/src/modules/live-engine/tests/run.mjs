import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('live-engine', ['test', ...process.argv.slice(2)])
