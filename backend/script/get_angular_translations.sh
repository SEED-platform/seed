#!/usr/bin/env bash

# If Lokalise CLI isn't installed, download the translation json files with
# the settings listed below (including comments, sorting from A-Z, and replacing
# empty translations with the base language).

# Then, as shown in the code below, move the unzipped .json files into the
# seed/static/seed/locales directory.

# Run from backend/
cd "$(dirname "$0")/.." || exit 1

# Use LOKALISE_TOKEN from the environment, or else from the repository root's .env
if [[ -z $LOKALISE_TOKEN && -f ../.env ]]; then
  LOKALISE_TOKEN=$(sed -n -E 's/^(export[[:space:]]+)?LOKALISE_TOKEN[[:space:]]*=[[:space:]]*//p' ../.env | tail -n 1 | tr -d "\"'\r")
  LOKALISE_TOKEN=${LOKALISE_TOKEN%%[[:space:]]*}
fi
if [[ -z $LOKALISE_TOKEN ]]; then
  echo "Missing LOKALISE_TOKEN. Copy .env.example to .env in the repository root and set it"
  exit 1
fi

# The legacy UI's strings are in the project's main branch
project_id=3537487659ca9b1dce98a7.36378626
tmp=tmp/angular_locales
dest=seed/static/seed/locales

mkdir -p $tmp

lokalise2                       \
  --token="$LOKALISE_TOKEN"     \
  --project-id="$project_id"    \
    file download               \
  --filter-langs=en_US,es,fr_CA \
  --format=json                 \
  --include-comments=true       \
  --export-sort=a_z             \
  --export-empty-as=base        \
  --unzip-to=$tmp               \
  --original-filenames=false

mv $tmp/locale/en_US.json $dest
mv $tmp/locale/es.json $dest
mv $tmp/locale/fr_CA.json $dest
rm -rf $tmp
