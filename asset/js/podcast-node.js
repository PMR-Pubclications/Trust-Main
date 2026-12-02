const express = require('express');
const app = express();
const PORT = process.env.PORT || 3000;

app.use(express.json());

// In-memory database array (you can replace this with a real database later)
let episodes = [
  {
    id: 1,
    title: "Episode 01: The Trust Forensics App",
    audioUrl: "/audio/the_trust_ferensics_app.mp3",
    tag: "Latest Release"
  },
  {
    id: 2,
    title: "Episode 02: Deep Dive",
    audioUrl: "/audio/episode2.mp3",
    tag: ""
  },
  {
    id: 3,
    title: "Episode 03: The Turning Point",
    audioUrl: "/audio/episode3.mp3",
    tag: ""
  },
  {
    id: 4,
    title: "Episode 04: Advanced Mechanics",
    audioUrl: "/audio/episode4.mp3",
    tag: ""
  },
  {
    id: 5,
    title: "Episode 05: Future Horizons",
    audioUrl: "/audio/episode5.mp3",
    tag: ""
  }
];

// GET API Endpoint to fetch all episodes
app.get('/api/episodes', (req, res) => {
  res.json(episodes);
});

// POST API Endpoint to drop a new episode dynamically
app.post('/api/episodes', (req, res) => {
  const { title, audioUrl, tag } = req.body;
  
  if (!title || !audioUrl) {
    return res.status(400).json({ error: "Title and audioUrl are required." });
  }

  const newEpisode = {
    id: episodes.length + 1,
    title,
    audioUrl,
    tag: tag || "New Drop"
  };

  episodes.push(newEpisode);
  res.status(201).json({ message: "Episode dropped successfully!", episode: newEpisode });
});

// JSON RSS Feed
app.get('/api/rss-feed', (req, res) => {
  // In production, you can read this from a database or parse your XML file dynamically
  const feedData = {
    items: [
      {
        title: "Episode 05: Future Horizons & Advanced Architecture",
        pubDate: "2026-09-26"
      },
      {
        title: "Episode 04: Advanced Mechanics & Design",
        pubDate: "2026-09-19"
      },
      {
        title: "Episode 03: The Turning Point",
        pubDate: "2026-09-12"
      }
    ]
  };
  res.json(feedData);
});


// XML RSS Feed
app.get('/xml/auto-feed.xml', (req, res) => {
  res.set('Content-Type', 'application/rss+xml');
  
  const rssXml = `<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd">
  <channel>
    <title>Innovative Concepts The Podcast</title>
    <link>https://yourdomain.com</link>
    <description>Discussions on advanced engineering, software architecture, and system design.</description>
    <language>en-us</language>
    
    <item>
      <title>Episode 05: Future Horizons</title>
      <pubDate>Fri, 26 Sep 2026 00:00:00 GMT</pubDate>
      <enclosure url="https://yourdomain.com/audio/episode5.mp3" type="audio/mpeg" length="12345678"/>
      <guid>https://yourdomain.com/audio/episode5.mp3</guid>
    </item>
    
        <item>
      <title>Episode 04: Future Horizons</title>
      <pubDate>Fri, 26 Sep 2026 00:00:00 GMT</pubDate>
      <enclosure url="https://yourdomain.com/audio/episode4.mp3" type="audio/mpeg" length="12345678"/>
      <guid>https://yourdomain.com/audio/episode4.mp3</guid>
    </item>
    
        <item>
      <title>Episode 03: Future Horizons</title>
      <pubDate>Fri, 26 Sep 2026 00:00:00 GMT</pubDate>
      <enclosure url="https://yourdomain.com/audio/episode3.mp3" type="audio/mpeg" length="12345678"/>
      <guid>https://yourdomain.com/audio/episode3.mp3</guid>
    </item>
    
        <item>
      <title>Episode 02: Future Horizons</title>
      <pubDate>Fri, 26 Sep 2026 00:00:00 GMT</pubDate>
      <enclosure url="https://yourdomain.com/audio/episode2.mp3" type="audio/mpeg" length="12345678"/>
      <guid>https://yourdomain.com/audio/episode2.mp3</guid>
    </item>
    
 <item>
  <title>Episode 01: Future Horizons</title>
  <description>In this episode, the host talks about walking away from his podcast to keep his sanity.</description>
  <itunes:summary>In this episode, the host talks about walking away from his podcast to keep his sanity.</itunes:summary>
  <itunes:keywords>podcast, ferensics, Trust, first responders, PMR Publications, Patriots Must Rise, INNOVATIVE CONCEPTS</itunes:keywords>
  <pubDate>Fri, 26 Sep 2026 00:00:00 GMT</pubDate>
  <enclosure url="https://yourdomain.com/audio/episode1.mp3" type="audio/mpeg" length="12345678"/>
  <guid>https://yourdomain.com/audio/episode1.mp3</guid>
</item>

    
  </channel>
</rss>`;

  res.send(rssXml);
});

app.listen(PORT, () => {
  console.log(`Podcast API server running on port ${PORT}`);
});
