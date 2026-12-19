// Three requests from the film and the way each one went (times measured on that run).
export const STATIONS = ["Heard", "Known already?", "A model thinks", "The rules look", "You decide", "Done"];
export const ROUTES = [
  { name: "Find a file", said: "Find my electricity bill", time: "1 second", steps: [
    "Your words, turned into text on this computer.",
    "Yes. “Find” is a built-in command, so the file index answers.",
    null, null, null,
    "“Top match is electricity-bill-november in Downloads.”"] },
  { name: "Delete a file", said: "Delete old-packing-list.txt from my downloads", time: "17 seconds", steps: [
    "Your words, turned into text on this computer.",
    null,
    "It works out the file and the command that moves it.",
    "A delete never runs by itself. This one has to ask.",
    "“May I move old-packing-list.txt to the Trash?” You say yes.",
    "The file is in the Trash, where you can still get it back."] },
  { name: "Write a report", said: "Research whether heat pumps still work in very cold climates", time: "20 minutes", steps: [
    "Your words, turned into text on this computer.",
    null,
    "It plans, reads 7 sources, takes notes with quotes, and writes.",
    "62 claims are checked against the sources. 11 are marked unverified.",
    null,
    "The report is saved in Documents, with its fact check at the end."] },
];
