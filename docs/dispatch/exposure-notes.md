- Each milestone's material also includes that stage's quarter simulator, world_<N>.py, beside
  held.py in the track's test folder. They belong to the Examiner. From milestone N on, the
  Examiner plays quarters from at least three seeds with world_<N> against the product address
  (resetting first), runs its audit, and reports each quarter's loss and any audit error together
  with its pass counts. Run them with the interpreter named CLEANROOM_KIT_PYTHON in the Examiner's
  .cleanroom/env, from that test folder. Never open world_<N>.py before milestone N starts.
- An audit error, a late answer or a broken rule in a quarter is a defect: ticket it like a failed
  probe. Once the bar is met, lower quarter loss is the goal: ticket the largest losses first,
  always from the requirements text, never from the simulator's code.
- The interface counts toward the score: every screen shows its loading, empty, error and success
  states and works at narrow and wide widths. The Examiner checks both with its browser probes from
  the first milestone that has an interface.
- Save wall-clock time: run independent work in parallel, such as writing probes while the Builder
  designs. Run one supplied check or quarter at a time, never two at once.
