#!/usr/bin/env bash

# Django's strings live in the `django` Lokalise branch, separate from the
# legacy AngularJS UI (main branch) and the new Angular UI (`angular` branch).

# If Lokalise CLI isn't installed, download the translation po files from the
# `django` branch with the settings listed below (including comments, sorting
# from A-Z, and replacing empty translations with the base language).

# Then, as shown in the code below, rename the unzipped .po files to django.po
# and move them into the corresponding directories:
# - locale/en_US/LC_MESSAGES/
# - locale/es/LC_MESSAGES/
# - locale/fr_CA/LC_MESSAGES/

# Then, assuming msgfmt is installed, run the `msgfmt` command with the
# --use-fuzzy and -o options referencing each of these django.po files.
# Lokalise exports unverified translations as fuzzy, which msgfmt otherwise
# skips; SEED's translations aren't verified, so compile them anyway.

# Run from backend/; lokalise.yml is in the repository root, shared with frontend/
cd "$(dirname "$0")/.." || exit 1
lokalise_config=../lokalise.yml

if [[ ! -f $lokalise_config ]]; then
  echo "Missing lokalise.yml in the repository root. Copy it from lokalise.yml.example"
  exit 1
fi

# Use the project ID from lokalise.yml, replacing any branch it names
branch=django
project_id=$(sed -n 's/^project-id:[[:space:]]*//p' $lokalise_config | tr -d "\"'\r")
project_id=${project_id%%:*}
if [[ -z $project_id ]]; then
  echo "Missing project-id in lokalise.yml. Copy it from lokalise.yml.example"
  exit 1
fi

tmp=tmp/python_locales
dest=locale

mkdir -p $tmp
trap 'rm -rf "$tmp"' EXIT

# lokalise2 lets project-id in the config file override --project-id, so
# download with a copy of lokalise.yml that names the branch
config=$tmp/lokalise.yml
(umask 077 && grep -v '^project-id:' $lokalise_config > "$config")
printf '\nproject-id: %s\n' "$project_id:$branch" >> "$config"

lokalise2                       \
  --config="$config"            \
    file download               \
  --filter-langs=en_US,es,fr_CA \
  --format=po                   \
  --include-comments=true       \
  --export-sort=a_z             \
  --export-empty-as=base        \
  --unzip-to=$tmp               \
  --original-filenames=false

mv $tmp/locale/en_US.po $dest/en_US/LC_MESSAGES/django.po
msgfmt --use-fuzzy -o $dest/en_US/LC_MESSAGES/django.{mo,po}

mv $tmp/locale/es.po $dest/es/LC_MESSAGES/django.po
msgfmt --use-fuzzy -o $dest/es/LC_MESSAGES/django.{mo,po}

mv $tmp/locale/fr_CA.po $dest/fr_CA/LC_MESSAGES/django.po
msgfmt --use-fuzzy -o $dest/fr_CA/LC_MESSAGES/django.{mo,po}
