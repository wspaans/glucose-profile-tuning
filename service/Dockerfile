FROM ghcr.io/houthacker/nightscout-autotune:latest

# Reused purely for its bundled oref0/nightscout-autotune toolkit
# (nightscout-autotune, oref0-upload-profile, convert-ns-profile — see
# docs/design-profile-tuning.md §1). Everything below adds our own HTTP
# layer on top; the base image's own entrypoint/CMD is replaced.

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
