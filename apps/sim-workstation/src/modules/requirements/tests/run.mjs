import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('requirements', ['test', ...process.argv.slice(2)])
