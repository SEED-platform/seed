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

project_id=3537487659ca9b1dce98a7.36378626
branch=django
tmp=tmp/python_locales
dest=locale

mkdir -p $tmp
trap 'rm -rf "$tmp"' EXIT

lokalise2                            \
  --token="$LOKALISE_TOKEN"          \
  --project-id="$project_id:$branch" \
    file download                    \
  --filter-langs=en_US,es,fr_CA      \
  --format=po                        \
  --include-comments=true            \
  --export-sort=a_z                  \
  --export-empty-as=base             \
  --unzip-to=$tmp                    \
  --original-filenames=false

mv $tmp/locale/en_US.po $dest/en_US/LC_MESSAGES/django.po
msgfmt --use-fuzzy -o $dest/en_US/LC_MESSAGES/django.{mo,po}

mv $tmp/locale/es.po $dest/es/LC_MESSAGES/django.po
msgfmt --use-fuzzy -o $dest/es/LC_MESSAGES/django.{mo,po}

mv $tmp/locale/fr_CA.po $dest/fr_CA/LC_MESSAGES/django.po
msgfmt --use-fuzzy -o $dest/fr_CA/LC_MESSAGES/django.{mo,po}
