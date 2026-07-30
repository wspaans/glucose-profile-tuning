import { Router } from "express";
import { getRun, listRuns } from "../db.js";
import { ConflictError, startAnalysis } from "../jobRunner.js";

const VALID_TRIGGER_TYPES = ["manual", "nightly"];
const NUMERIC_FIELDS = ["autosensMin", "autosensMax", "min5mCarbImpact"];

/**
 * Builds the `/analyses` routes (mounted under the API-key-gated `/v1`
 * router in `app.js`). Backs FR2's job API: trigger a run, poll its status,
 * and list run history (the latter also backs FR7/FR9's history views).
 *
 * @param {import("node:sqlite").DatabaseSync} db
 * @param {import("../config.js").Config} config
 * @param {typeof import("node:child_process").spawn} [spawnFn] - threaded
 *   through to `startAnalysis` purely for test injection; production
 *   callers omit it and get the real `child_process.spawn`.
 * @returns {import("express").Router}
 */
export function analysesRouter(db, config, spawnFn) {
  const router = Router();

  router.post("/analyses", (req, res) => {
    const parsed = parseAnalysisRequest(req.body);
    if (!parsed.ok) {
      res.status(400).json({ error: parsed.error });
      return;
    }
    try {
      const id = startAnalysis(db, config, { ...parsed.value, triggerType: "manual" }, spawnFn);
      res.status(202).json({ id, status: "pending" });
    } catch (err) {
      if (err instanceof ConflictError) {
        res.status(409).json({ error: err.message });
        return;
      }
      throw err;
    }
  });

  router.get("/analyses/:id", (req, res) => {
    const run = getRun(db, req.params.id);
    if (!run) {
      res.status(404).json({ error: "not found" });
      return;
    }
    res.json(serializeRun(run));
  });

  router.get("/analyses", (req, res) => {
    const { trigger, limit } = req.query;
    if (trigger !== undefined && !VALID_TRIGGER_TYPES.includes(trigger)) {
      res.status(400).json({ error: "trigger must be 'manual' or 'nightly'" });
      return;
    }

    let parsedLimit;
    if (limit !== undefined) {
      parsedLimit = Number.parseInt(limit, 10);
      if (!Number.isInteger(parsedLimit) || parsedLimit <= 0) {
        res.status(400).json({ error: "limit must be a positive integer" });
        return;
      }
    }

    const runs = listRuns(db, { triggerType: trigger, limit: parsedLimit });
    res.json(runs.map(serializeRun));
  });

  return router;
}

/**
 * Validates and normalizes a `POST /v1/analyses` request body into
 * `NewRunParams` (minus `triggerType`, which the route itself sets — this
 * endpoint only ever creates `manual` runs; `nightly` runs are created
 * in-process by the scheduler, see docs/design-profile-tuning.md §3.4, not
 * over HTTP).
 *
 * @param {unknown} body
 * @returns {{ ok: true, value: Omit<import("../db.js").NewRunParams, "triggerType"> } | { ok: false, error: string }}
 */
export function parseAnalysisRequest(body) {
  if (typeof body !== "object" || body === null) {
    return { ok: false, error: "request body must be a JSON object" };
  }

  const { days, profileName, autosensMin, autosensMax, insulinType, min5mCarbImpact, uamAsBasal } = body;

  if (!Number.isInteger(days) || days <= 0) {
    return { ok: false, error: "days must be a positive integer" };
  }
  if (uamAsBasal !== undefined && typeof uamAsBasal !== "boolean") {
    return { ok: false, error: "uamAsBasal must be a boolean" };
  }
  if (profileName !== undefined && (typeof profileName !== "string" || profileName.length === 0)) {
    return { ok: false, error: "profileName must be a non-empty string" };
  }
  if (insulinType !== undefined && typeof insulinType !== "string") {
    return { ok: false, error: "insulinType must be a string" };
  }

  const numericValues = { autosensMin, autosensMax, min5mCarbImpact };
  for (const field of NUMERIC_FIELDS) {
    const value = numericValues[field];
    if (value !== undefined && typeof value !== "number") {
      return { ok: false, error: `${field} must be a number` };
    }
  }
  if (autosensMin !== undefined && autosensMax !== undefined && autosensMin > autosensMax) {
    return { ok: false, error: "autosensMin must not be greater than autosensMax" };
  }

  return {
    ok: true,
    value: {
      days,
      profileName,
      autosensMin,
      autosensMax,
      insulinType,
      min5mCarbImpact,
      uamAsBasal: uamAsBasal ?? false,
    },
  };
}

/**
 * Converts a raw `analysis_runs` row into the shape returned over HTTP: the
 * four `*_json` columns (stored as TEXT) are parsed into real JSON values
 * instead of being sent back as double-encoded strings.
 *
 * @param {object} row
 * @returns {object}
 */
export function serializeRun(row) {
  const {
    current_profile_json: currentProfileJson,
    proposed_profile_json: proposedProfileJson,
    staged_profile_json: stagedProfileJson,
    staging_decisions_json: stagingDecisionsJson,
    ...rest
  } = row;
  return {
    ...rest,
    current_profile: parseJsonColumn(currentProfileJson),
    proposed_profile: parseJsonColumn(proposedProfileJson),
    staged_profile: parseJsonColumn(stagedProfileJson),
    staging_decisions: parseJsonColumn(stagingDecisionsJson),
  };
}

function parseJsonColumn(value) {
  return value == null ? null : JSON.parse(value);
}
