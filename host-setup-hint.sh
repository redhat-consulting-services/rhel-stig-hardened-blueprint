# shellcheck shell=sh
# Login hint until host-setup has been run or skipped
if [ ! -e /etc/host-setup.done ] && [ -t 1 ]; then
  printf '\n  \033[1mThis host has not been set up yet.\033[0m\n'
  printf '  Run:  sudo host-setup\n'
  printf '  Or:   sudo host-setup --skip   (if cloud-init / VMware customization already did it)\n\n'
fi
