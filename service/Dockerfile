FROM ghcr.io/houthacker/nightscout-autotune:latest

# Patch stale Alpine OS packages (curl, jq, openssl, expat, musl, openssh,
# pcre2, zlib) without touching the bundled oref0/nightscout-autotune Node tree.
RUN apk upgrade --no-cache

# Reused purely for its bundled oref0/nightscout-autotune toolkit
# (nightscout-autotune, oref0-upload-profile, convert-ns-profile — see
# docs/design-profile-tuning.md §1). Everything below adds our own HTTP
# layer on top; the base image's own entrypoint/CMD is replaced.

# Upstream bugfix: /converter/bin/app.sh builds its `convert-ns-profile`
# invocation with an unquoted `$NS_PROFILE` (verified against
# houthacker/nightscout-autotune@main's bin/app.sh). Any profile name
# containing a space — e.g. oref0-upload-profile's own hardcoded
# "OpenAPS Autosync" staging target, or any real NS/AAPS profile a human
# named with a space — gets word-split by the shell into multiple argv
# tokens, and main.js's `command-line-args` parser (only `ns-host` is a
# `defaultOption` slot) throws `UNKNOWN_VALUE` on the orphaned second word.
# Quoting the reference here is the one-line fix; the trailing grep makes
# a future upstream image update that reformats this line fail the build
# loudly instead of silently reintroducing the bug.
RUN sed -i 's/--profile \$NS_PROFILE/--profile "$NS_PROFILE"/' /converter/bin/app.sh && \
    grep -q '"\$NS_PROFILE"' /converter/bin/app.sh

WORKDIR /app
COPY package.json ./
RUN npm install --omit=dev
COPY src ./src

ENV PORT=8080
EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s CMD \
  node -e "fetch('http://localhost:'+(process.env.PORT||8080)+'/healthz').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"

ENTRYPOINT []
CMD ["node", "src/index.js"]
