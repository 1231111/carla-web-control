import { runModuleCommand } from '../../../../tools/module.mjs'
runModuleCommand('simulation', ['test', ...process.argv.slice(2)])
