# A virtual hand from one Wii Remote

*Research proposal · December 28, 2026 · Wii Remote Plus (RVL-036)*

Can a player make a quick circle, stop, and see a virtual hand follow the same path and settle at the same instant?

In the imagine game, players invent rules by voice and teach controls by moving. Before asking the game to interpret a gesture, give players a way to see exactly what the system thinks they did. The first prototype draws one hand gripping a controller. No room camera, headset or body markers are required during play.

### The first experiment

Render a hand above a table with three painted targets. Ask players to sweep between targets, turn a key in place, and trace a loop back to the starting point. A tracker that confuses rotation with translation will slide across the table during the key turn. A tracker that hides drift by pulling toward center will move during a deliberate hold.

> **Hypothesis.** A model that learns short movements can reduce displacement error over 250 ms while preserving the immediate response of direct gyro tracking.

### What the evidence supports

**ArmPoser**

A single watch yielded 10.27 cm wrist error averaged across four dataset medians, with shoulders aligned. Five future samples at 30 Hz add about 170 ms of delay. A live game needs a causal alternative.

**WearMoCap**

The watch-only model averaged 12.17 cm wrist error with one person held out at a time. A player can bend the wrist while the forearm stays still, so a controller requires a different sensor model.

**3DRing**

A ring IMU plus sparse optical measurements illustrates how intermittent observations can help. The Wii bar supplies different geometry. Test it separately from the inertial-only system.

### What remains unknown

A constant spatial offset cancels when we measure how far the hand moved. Delay, wrong direction and sliding after a stop remain visible. The published wrist errors above cannot tell us how well a handheld tracker will perform on that test.

## What the model learns

Estimate the motion of one point fixed in the grip. Animate the fingers in a fixed grasp and let the player choose a comfortable origin.

### Keep the fast path simple

At startup, hold still to estimate gyro bias, then point forward and press A to set the heading and origin. Integrate angular velocity to update orientation. Correct tilt using gravity when acceleration is low. Heading will drift, so provide an explicit recenter button. Rotate acceleration into the initial play frame and remove gravity using the measured sensor convention.

Log raw reports, monotonic arrival times, buttons, calibration, rendered poses and frame times. Measure packet jitter, gaps and clipping on the actual RVL-036 before choosing a model rate. Replay the same stream through every candidate.

### Three competing implementations

**A Physical baseline**

Use damped velocity integration, a stillness detector and a soft reach limit. Add a rotation-only version to test whether translation helps at all.

**B Learned motion**

Train a small causal temporal convolutional network on recent inertial measurement unit (IMU) samples and orientation. Predict grip velocity, probability of rest and uncertainty. Integrate at each update. A stationary hand keeps its position.

**C Hybrid**

Use A for immediate response. Let B correct velocity in proportion to its confidence. Reject large corrections after packet loss. Compare with a separate optional variant that uses visible sensor-bar points.

### The loss rewards timing and direction

For each interval h, subtract the grip position at time t − h from its position at t. Compare this displacement vector with the reference vector at exactly the same timestamps. Apply a Huber penalty per axis to reduce the influence of outliers.

> **Training loss** = weighted displacement error at 50, 100, 250, 500 and 1,000 ms  +  velocity error  +  stillness classification loss  +  speed penalty during true holds.

Normalize each term on the training split and select weights on validation players. Use a separate held-out test. Never shift predictions in time to improve scores. Keep game objectives outside the tracker so a predicted target cannot pull the hand toward a successful hit.

## How we decide what to ship

First establish that players can feel the difference. Then test whether the improvement survives a new player, a new grip and a second day.

### Build the reference rig

Record the remote and an independent six-degree-of-freedom tracker rigidly attached to it in a development setup. Measure the offset to the grip, align clocks with a shared trigger, and verify alignment with repeated taps. Check known travel distances and stationary noise. Without a reference, report endpoint tests and player judgments only.

### Collect paired motions

Start with four pilot players over two days. Mix fast and slow sweeps, pure twists, figure eights, stops away from center, grip changes and unscripted play. Repeat seated and standing. For pretraining, simulate a controller rigidly attached to a moving hand, including sensor offset, bias and packet gaps. Reserve real trials to test transfer.

Freeze the protocol before a fresh cohort of 12 players. Keep entire players out of training and tuning. Compare anonymous variants in randomized order. If testing personalization, use only day-one calibration and score day two separately. Report per-player differences and uncertainty. Treat this as a pilot for a larger study.

### Apply provisional decision criteria

**Motion quality**

Seek at least 20% lower median 250 ms displacement error versus A on moving trials. Report the 95th percentile, path direction, angular error and drift over 10-second holds separately.

**Responsiveness**

Budget at most 5 ms additional processing at the 95th percentile. Measure actual motion-to-display delay with a physical trigger and screen photodiode. Report it separately from inference time.

**Player control**

Advance only if at least 9 of 12 prefer the learned variant to A, with no increase in median hold drift or target misses. Otherwise retain A. If rotation alone wins, expose translation only in games that benefit.

### Next test

Let the game agent compare tilt and lateral movement for pushing a pendulum cart. Replay both mappings, then test live recovery from an unexpected push. Freeze the mapping during scored play.

### References

- [ArmPoser — SUI 2026  ·  Methods and results](https://arxiv.org/abs/2609.08806)

- [WearMoCap — Watch-only evaluation](https://pmc.ncbi.nlm.nih.gov/articles/PMC11738771/)

- [3DRing — CHI 2026  ·  Optical and inertial fusion](https://pi.cs.tsinghua.edu.cn/wp-content/uploads/2026/04/3772318.3791028.pdf)

