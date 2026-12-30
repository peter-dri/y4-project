# Video model check

The brief asks for three checks before automatic video scoring is built. This page records what was found on 30 December 2026. Nothing here measures accuracy on students' videos.

## Result

| Check | Finding |
|---|---|
| Can the weights be obtained? | Yes. The authors publish them in [DariusAf/MesoNet](https://github.com/DariusAf/MesoNet). `Meso4_DF`, trained on deepfakes, is used unchanged. |
| Does the licence permit this use? | Yes. The repository is under Apache 2.0. Keep its notice and cite the paper. |
| Do they run correctly? | Yes, on the few samples available. See below. |

All three passed, so automatic scoring was built. It is **off by default**, for the reasons under "Why it is off".

## Does it run correctly?

The network is written out in `screening/mesonet.py`, so no deep-learning library is needed. On the authors' four sample images it gives the same scores, to three decimals, as a separate PyTorch version of the published layers:

| Authors' sample | Score (1 = manipulated) |
|---|---|
| df00204 (manipulated) | 0.952 |
| df01254 (manipulated) | 0.975 |
| real00240 (genuine) | 0.010 |
| real00772 (genuine) | 0.003 |

It was also run on 50 public-domain NASA portraits from Wikimedia Commons. A large enough face was found in 47, and none was flagged. This shows that the model runs sensibly, not how it would treat students:

- They are studio photographs, not compressed phone or webcam video.
- Almost all show light-skinned men, so they say little about Tharaka students.
- Several people appear more than once, so no confidence interval is given.

## Why it is off

- The model dates from 2018 and learned from the manipulation methods of that time. The authors of the [Celeb-DF dataset](https://arxiv.org/pdf/1909.12962) report a frame-level AUC of 54.8 for Meso4 on their newer deepfakes, where 50 is guessing.
- Two manipulated samples are far too few to say how often it misses manipulation.
- It has not been tested on video from Tharaka students, and no false-positive or false-negative rate has been measured here. Reports say "Not yet evaluated".

Switch it on with `manage.py video_scoring on` only for a study that measures these rates, or once they are known.

## Face detector

Faces are found with [YuNet](https://huggingface.co/opencv/face_detection_yunet), published by OpenCV under the MIT licence. It is used in both modes and does not judge whether a face is genuine.

## Citation

Afchar, D., Nozick, V., Yamagishi, J., & Echizen, I. (2018). MesoNet: a Compact Facial Video Forgery Detection Network. IEEE Workshop on Information Forensics and Security.
