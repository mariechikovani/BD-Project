// Example queries for the text database `bd_text_pipeline` (read-only).
//
// Run all of them:   mongosh mongodb://127.0.0.1:27017/bd_text_pipeline docs/text/mongodb_queries.js
// Or paste one query at a time into the MongoDB Compass shell (mongosh tab).
// Without mongosh:   python src/run_text_pipeline.py mongo-queries   (same queries, Python)
//
// Expected results are from the run on 2026-11-03, saved in
// data/processed/text/mongo_query_results.json. Report section 5.1 shows Q1, Q3 and Q4.

const LLM = "local_llm_label_scoring";   // main crypto sentiment method

// Q0. Validation: documents in each collection.
// Expected: annotations 197,888; documents 64,007; documents_holdout_2025 34,587;
// expansion_documents 16,748; expansion_documents_holdout_2025 14,855; document_targets 1,252
db.getCollectionNames().sort().forEach(c => print(c, db[c].countDocuments({})));

// Q1. Sentiment labels by target and label (all completed local-model labels).
// Expected: BTC 1,384 positive / 1,367 neutral / 1,108 negative / 53 unclear;
//           ETH 1,290 / 643 / 620 / 21; crypto_general 286 / 131 / 153 / 0  (total 7,056)
printjson(db.annotations.aggregate([
  {$match: {method_id: LLM, status: "ok"}},
  {$group: {_id: {target: "$target_id", label: "$label"}, n: {$sum: 1}}},
  {$sort: {"_id.target": 1, "_id.label": 1}}
]).toArray());

// Q2. Current labels only: drop the older labels that a corrected label replaces.
// Expected: 7,056 labels, 30 replaced, 7,026 current
const replaced = db.annotations.distinct("supersedes_annotation_id",
  {method_id: LLM, supersedes_annotation_id: {$ne: null}});
print("replaced:", replaced.length,
      "current:", db.annotations.countDocuments({method_id: LLM, status: "ok", _id: {$nin: replaced}}));

// Q3. Eligible news and official documents for prediction date 2024-01-11
// (text published on 10 January 2024 UTC, the day spot Bitcoin ETFs were approved).
// Expected: newsbtc 21, sec_speeches_statements 4
printjson(db.expansion_documents.aggregate([
  {$match: {"daily.boundary_utc": "2024-01-11", "eligibility.eligible": true}},
  {$group: {_id: "$source.source_key", n: {$sum: 1}}},
  {$sort: {n: -1}}
]).toArray());

// Q4. One document with its label: the SEC dissent on the spot Bitcoin ETF approval.
// Expected: { target_id: "BTC", label: "negative" }
printjson(db.annotations.find(
  {document_id: "sec_speeches_statements:crenshaw-statement-spot-bitcoin-011023",
   method_id: LLM, status: "ok"},
  {_id: 0, target_id: 1, label: 1}).toArray());

// Q5. Daily BTC net tone of news articles for one week (joins documents to labels).
// net_tone = (positive - negative) / labels. Matches text_daily_features in the
// handover ZIP (channel news, target BTC, content group news_other).
// Expected: 01-08 0.5, 01-09 -0.6, 01-10 0.75, 01-11 0.4286, 01-12 0.75, 01-13 0.5, 01-14 0
printjson(db.expansion_documents.aggregate([
  {$match: {"daily.boundary_utc": {$gte: "2024-01-08", $lte: "2024-01-14"},
            "eligibility.eligible": true, channel: "news"}},
  {$lookup: {from: "annotations", localField: "document_id", foreignField: "document_id", as: "a"}},
  {$unwind: "$a"},
  {$match: {"a.method_id": LLM, "a.status": "ok", "a.target_id": "BTC", "a._id": {$nin: replaced}}},
  {$group: {_id: "$daily.boundary_utc", n: {$sum: 1},
            pos: {$sum: {$cond: [{$eq: ["$a.label", "positive"]}, 1, 0]}},
            neg: {$sum: {$cond: [{$eq: ["$a.label", "negative"]}, 1, 0]}}}},
  {$project: {_id: 0, boundary_utc: "$_id", n_labels: "$n",
              net_tone: {$round: [{$divide: [{$subtract: ["$pos", "$neg"]}, "$n"]}, 4]}}},
  {$sort: {boundary_utc: 1}}
]).toArray());

// Q6. Validation: no source record is stored twice. Expected: 0 for every collection.
["documents", "documents_holdout_2025", "expansion_documents", "expansion_documents_holdout_2025"]
  .forEach(c => {
    const dup = db[c].aggregate([
      {$group: {_id: {s: "$source.source_key", r: "$source_record_id"}, n: {$sum: 1}}},
      {$match: {n: {$gt: 1}}}, {$count: "groups"}]).toArray();
    print(c, "duplicate groups:", dup.length ? dup[0].groups : 0);
  });
