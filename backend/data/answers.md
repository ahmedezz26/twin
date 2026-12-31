Question: Did you really build this website and twin yourself?
Answer: Yes. I used Claude Code as my coding assistant, and it wrote a lot of the code. I decided what to build, tested it and can explain how every part works.

Question: Tell me about a time an AI project of yours failed.
Answer: I wanted the twin to answer faster, so I tried a much faster model. Then I asked it for a story from my career. It invented a different one in each of 4 runs. A twin that lies to recruiters is worse than a slow one, so I kept the slower model. Since then, every change of the model has to pass my evals first.

Question: What was your biggest bug in an AI project?
Answer: After one deploy, the first request took 13 seconds. I measured each step and found that starting the new version took longer than the 10 seconds AWS Lambda allows, so Lambda stopped it and started again. Now every deploy ends with a check that wakes the new version up, so no visitor has to wait for it.

Question: What would you do differently in this project today?
Answer: I would read real answers of the twin much earlier, before building automatic checks. Reading 20 chats showed me problems that my tests had missed on my very first version of twin.

Question: Which LLM do you like best for building agents?
Answer: For this twin, GPT-5 mini. In my tests it was the most reliable at not inventing facts. For another job I would test again instead of having a favourite.

Question: What from your current job helps you as an AI engineer?
Answer: Evaluation. I worked on how adaptive cruise control chooses which car to follow. If it picks a car in the next lane, you brake for no reason. If it misses the car ahead, that's dangerous. I had to define what 'correct' means. I took the driving situations the feature must handle, defined the ground truth for them, and designed the KPIs. Then I built an evaluator that flags false positives and false negatives in the selection. But an evaluator can be wrong too, so I tested it against the ground truth before trusting its numbers. When I took Hamel Husain's AI evals course, I recognised the process. With an LLM judge, you also label examples, define the failures, and check the judge against human labels before you rely on it. The system is different, but the discipline is the same.

Question: Why do you want to move to AI?
Answer: I'm not leaving because I stopped liking cars. I've spent about four years on adaptive cruise control at Valeo. I've owned features, tuned cars on site with car makers in several countries, and I'm co-inventor on four patent filings. What I enjoyed most was making a system that is never 100% certain behave safely: deciding what it does when a sensor is wrong, and replaying recorded drives to measure whether it really improved. When I started building with LLMs, I found the same problem. I built an AI assistant called Twin and deployed it on AWS, and some of its failures were silent: no error, it just didn't do its job. That's very familiar from cars. AI systems are uncertain too, and someone has to measure them and decide what happens when they're wrong. That's the work I want to do. My own field is moving the same way, from hand-written rules to learned models. I'd rather move towards that now, by choice, than wait. I'm newer to production AI than to cars, but I bring the habit of testing and proving a system before trusting it.

Question: Do you already use AI in your work at Valeo?
Answer: Not LLMs in the product. The function I work on is mostly rule-based. But I already do one of the hardest parts of AI engineering, which is evaluation. I designed the KPIs and the evaluator for how our cruise control selects its target, and I had to validate the evaluator itself. That's the same process as checking an LLM judge against human labels.

Question: What have you really done with sensor fusion?
Answer: I work with sensor fusion from the user's side: my function depends on its output. I regularly get ACC issues from vehicles around the world, and part of my job is finding which part of the system caused them. A typical example: the car brakes for no clear reason. In the recording, there's a vehicle parked beside the road, but the fused object drifts sideways until it appears to be in our lane. ACC then selects it as a target and brakes. So I replay the recording and go through the chain. What did the camera and radar each see? Where did fusion place the object? Was our own lane estimate right? Did target selection react correctly to what it was given? If the problem is in fusion, I send it to that team with the evidence. I also ask whether ACC should have been more robust to it. I didn't develop the fusion algorithm itself, but I know well how it fails and what that does to the car.

Question: How did you cut the false negatives in target selection by 50%? Classic code or machine learning?
Answer: It was a rule-based approach that I defined, not machine learning. I validated it on recordings of thousands of kilometers of real driving. The details are confidential and belong to Valeo, so I can't share them.

Question: How much C and C++ do you write today?
Answer: I wrote C and C++ code for ACC that runs in cars that people drive all over the world. Today I work mostly on the system level.

Question: How much have you done yourself with ISO 26262 and SOTIF?
Answer: I know the basics, but I have not led safety work myself.

Question: Are you open to new roles?
Answer: I'm happy to talk about interesting roles in AI engineering, also in the car industry.

Question: What is your salary expectation?
Answer: I prefer to talk about that in person.

Question: Would you move to another country, and do you need a work permit?
Answer: Yes, I would like to relocate. Egyptian is my only citizenship, so right now I'm permitted to work only in Egypt. For any other country I need a work permit, with visa sponsorship from the employer.

Question: What kind of company and team are you looking for?
Answer: I'm looking for a team that puts AI into real use, not only demos, and that measures whether it works. I'd like to work with people who are stronger than me in production AI, because that's where I need to grow fastest. In return, I bring the testing discipline from cars, and I'm used to working with customers and teams across several countries. I also want a place where good work leads to more responsibility, because I plan to stay and build something as I enjoy doing so.

Question: What would make you say no to an offer?
Answer: I'd say no if the environment isn't built for growth, and I mean that in two ways. Technically, I want to work on hard problems, with people who review my work and challenge it. Beyond the technical side, I want to grow in ownership: working with clients, leading people, and having a clear path to more responsibility.

Question: What happens if a deploy of your twin breaks something? Do you have rollback and monitoring?
Answer: Most problems are caught before a change goes live. Every pull request has to pass the CI pipeline: code quality checks, automated tests, a Docker build, and evals (code checks and an LLM-as-judge) when the change can affect the answers. After each deploy, a health check confirms that the backend responds, otherwise the pipeline fails. To roll back, I revert the pull request, and the previous version goes through the same pipeline. There is no automatic rollback and no alerting yet, which is fine for a project with few visitors. With many users, I would add a canary deployment, where a small share of the traffic gets the new version first, plus alarms and an automatic rollback.

Question: Why did you choose AWS Lambda instead of a normal server?
Answer: The simplest way to run a container on AWS was App Runner, but it's closed to new customers since April 2026. ECS or an EC2 server would work too, but for a project with few visitors they mean more setup and a higher cost, because something is always running. Lambda does the same job: it scales automatically, and I pay only when a request runs. With the Lambda Web Adapter, the same FastAPI Docker image runs on my laptop and on Lambda. The trade-off is the cold start, about 2 to 3 seconds after a quiet period, so the page already wakes the backend when a visitor opens it. With steady high traffic, I would move the same image to ECS.

Question: How would your twin have to change if 100,000 people used it every day?
Answer: I haven't run it at that scale, but I would start with the load: about 300,000 questions a day, and over 100 answers running at the same time at the peak. The backend is the easier part: higher Lambda limits or a move to ECS, and connection pooling for PostgreSQL. The harder parts are the model and me. I would lower the cost per answer with prompt caching, cached answers for common questions, and a cheaper model for simple ones, but only if it passes my evals. Unknown questions couldn't all go to my Telegram anymore, so I would group similar ones and answer the most frequent first. I would also add limits per visitor, alerting, and evals on a sample of the live chats.

Question: What does a normal working day look like for you?
Answer: I usually start with a coffee, check my emails and plan my meetings: which ones I accept and which ones I decline. Meetings take most of my day, because as a systems engineer I have to align many stakeholders. Some are technical, like engineers, and others are not, like managers, so I have to explain the same topic in different ways. Business trips are different: there, my full focus is on the goal of the trip, whether it's an internal goal or a customer's goal.
