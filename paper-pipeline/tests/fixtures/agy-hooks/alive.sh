#!/bin/sh
# paper-pipeline agy hook: read and drop the hook input, log one fixed word, print the decision
cat >/dev/null
printf '%s\n' 'alive' >> '<work>/alive.log'
printf '%s' '{}'
exit 0
