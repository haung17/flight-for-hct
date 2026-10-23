# Source and local adaptation

This is a local adaptation of [jinchanchai8-collab/flight-watch](https://github.com/jinchanchai8-collab/flight-watch), based on commit `48d791e54b0d9d5b8e6de7fe9e372f646d325cee` (2026-10-23).

The original README is preserved as `README.upstream.md`. The upstream flight processing, configuration structure, and optional site template are retained and modified. Author history and notification state were not imported. The other reviewed project, [waltwait/flight-tracker](https://github.com/waltwait/flight-tracker), is a reference only; its source was not copied here.

At retrieval, upstream contained no LICENSE file. No new license or redistribution permission is asserted for upstream code. This checkout is prepared for the user's local adaptation; public redistribution should follow permission from the original author.

Changes include Discord notifications, strict round-trip checks, API pagination and errors, comparable itinerary history, cold-start observations, explicit cache limitations, safe configuration, durable notification state, and automated tests. The old LINE delivery and mistake-fare learning are disabled/replaced.
