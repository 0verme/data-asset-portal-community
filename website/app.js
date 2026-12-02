// A collapsed recording should stop playing until the visitor starts it again.
for (const disclosure of document.querySelectorAll("details")) {
  const video = disclosure.querySelector("video");
  if (video) disclosure.addEventListener("toggle", () => {
    if (!disclosure.open) video.pause();
  });
}
