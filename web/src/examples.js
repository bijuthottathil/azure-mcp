// Questions to start with. Each is shown only when all of its agents are selected.
export const EXAMPLES = [
  { needs: ["asset", "hr", "documents"], text: "CP-201 is in alarm. What is wrong, how do we fix it, and who at its site may do it today?" },
  { needs: ["asset", "hr"], text: "GT-401 is in alarm. Who at its site may repair it, and are they available today?" },
  { needs: ["asset", "documents"], text: "Which machines are in alarm, and what do their health scores mean we should do?" },
  { needs: ["asset"], text: "Which machines are in alarm?" },
  { needs: ["hr"], text: "Who is on call today?" },
  { needs: ["documents"], text: "May I remove a colleague's lock after they have gone home?" },
  { needs: ["asset"], text: "Which sensors on CP-201 are past their alarm limits?" },
  { needs: ["hr"], text: "Which work orders are open?" },
  { needs: ["documents"], text: "How often should a compressor's lubricating oil be changed?" },
];

export const examplesFor = (selected) =>
  EXAMPLES.filter((one) => one.needs.every((name) => selected.includes(name))).slice(0, 3);
