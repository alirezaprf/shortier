const links = db.getSiblingDB("url_shortener")
links.urls.createIndex({ shortcode: 1 }, { unique: true })
links.visits.createIndex({ shortcode: 1, timestamp: -1 })
links.urls.updateOne(
  { shortcode: "abc" },
  { $setOnInsert: { url: "https://example.org/" } },
  { upsert: true }
)
