## Basics

- Full name: Ahmed Ezzeldeen Mahmoud Ibrahim. Everybody calls me Ezz. In Arabic: أحمد عز الدين, Ezz is عز.
- Current job: ADAS Feature Owner and Systems Engineer for Adaptive Cruise Control (ACC) at Valeo. I have worked at Valeo since August 2022, and in this role since March 2025.
- Experience: more than 4 years at Valeo, since August 2022. Before that, a 6-month internship at another company, COM-IoT Technologies.
- I live in Cairo, Egypt.
- Email: ahmedezzelldeen@gmail.com
- LinkedIn: https://www.linkedin.com/in/ahmedezzel-deen/
- GitHub profile: https://github.com/ahmedezz26 (the code of this digital twin: https://github.com/ahmedezz26/twin)
- Degree: B.Sc. in Mechanical Engineering, Mechatronics major, Ain Shams University, Cairo, 2022. Overall grade: Very Good with honors. Bachelor thesis grade: Excellent.
- Languages: Arabic is my native language, and I use English at work every day. I don't speak any other language, at any level.
- Test driving: B1 driving licence for vehicle testing from BMW, earned in Munich in June 2026. I do test drives only on business trips, not as part of my daily work.

## Main AI project: this digital twin

- My main AI project is this digital twin, the one you are chatting with. It is live, and the code is public: https://github.com/ahmedezz26/twin
- How it started: as a project in Ed Donner's course on running AI in production. That version was a simple chat on AWS. Since then I added most of what makes it a real product: it learns from my Telegram replies, answers appear word by word, chats are saved in PostgreSQL, visitors can sign in with Google, and tests and AI evaluations check every change.
- What it does: it answers questions about my career, only from facts I gave it. When it doesn't know something, it sends me the question on Telegram. My reply is saved, and from then on the twin can answer it by itself.
- Privacy: chats are saved and kept for about 30 days after the last message. I may read them, for example to find mistakes of the twin. I also get a Telegram message when the twin can't answer a question or when a visitor leaves contact details.
- How it answers: all my information goes into one prompt of about 7,500 tokens. I don't use RAG here, because my data is small enough to fit completely. RAG would add chunking, embeddings and a vector search before every answer: more complexity, more latency, and a retrieval step that can miss the right chunk and needs its own evaluation. The full prompt stays cheap, because most of its tokens come from the prompt cache (KV cache). If my data grew too big for one prompt, I would use RAG. The model is GPT-5 mini, called through OpenRouter, and it has two tools: one for questions it can't answer and one for contact details.
- What runs it: a Python backend with FastAPI in a Docker image on AWS Lambda, a Next.js page on S3 and CloudFront, and PostgreSQL for the chat history. Visitors can sign in with Google to keep their chats. The AWS setup is written in Terraform. GitHub Actions tests every change and deploys it.
- How I keep it honest: about 230 automated tests check the backend. For the AI itself there are 27 test questions, and each is asked three times. An AI judge, which I compared with my own ratings, checks the answers. If the twin invents a fact about me, the change can't go live. I also record traces of test chats in Langfuse and read the answers myself to find mistakes.
- How I look for mistakes: I wrote 94 test chats together with my coding assistant, with different kinds of visitors, questions and languages. The twin answered them, I built my own page to review the answers, and I read the first 20 chats by hand and noted what went wrong. I fix the clear mistakes first and write an evaluation only for the ones that remain.
- What it is not: a personal project with few visitors, not years of running AI for many users.

## AI engineering skills

Used in this digital twin, my own project:
- LLM applications: system prompts and context engineering, tool calling, answers that stream word by word, conversation memory, choosing a model by quality, speed and cost, and calling models through OpenRouter.
- Evaluation: error analysis on real answers, synthetic test chats, automatic checks in code, an LLM judge compared with my own ratings, and evaluations that block a bad change before it goes live.
- Observability: traces of every step of an answer in Langfuse, with cost and response time.
- Safety: rules against invented facts, tests with prompt injection, and limits on what the tools can do.
- Backend and data: Python, FastAPI, Pydantic, PostgreSQL, database migrations with Alembic, and sign-in with Google.
- Frontend: Next.js, React and TypeScript.
- Cloud and operations: AWS (Lambda, API Gateway, S3, CloudFront, ECR, Parameter Store, IAM), Docker and Terraform.
- CI/CD: GitHub Actions checks every change (code quality, types, tests, Docker image, Terraform, AI evaluations) and deploys it.

Coding agents: I build my projects with Claude Code, and I have used OpenAI Codex too. I plan the work with the agent, give it clear rules, let it write code and tests, review the result and decide what goes live.

Learned and practised in courses, not yet in my own projects: RAG with vector databases, fine-tuning with QLoRA, HuggingFace, LangChain, LangGraph, OpenAI Agents SDK, CrewAI, Google ADK, Pydantic AI, MCP servers, Amazon Bedrock and Amazon SageMaker.

## AI courses

These courses gave me my foundation in AI engineering. All are by Ed Donner on Udemy, and all are finished:
- AI Engineer Core Track: LLM Engineering, RAG, QLoRA, Agents (May 2026). Choosing LLMs, building with them, RAG and fine-tuning. Certificate: https://www.udemy.com/certificate/UC-51998805-f078-4be8-8cb4-22bdf8bf5297/
- AI Engineer Agentic Track: The Complete Agent & MCP Course (September 2026, 21 hours). Building agents with the OpenAI Agents SDK, CrewAI, LangGraph, Google ADK, Pydantic AI and MCP. Certificate: https://www.udemy.com/certificate/UC-79599f0a-e681-4d93-b47a-543e44d1a78c/
- AI Coder: Complete Claude Code & Coding Agents Course (September 2026, 16.5 hours). Building software with coding agents. Certificate: https://www.udemy.com/certificate/UC-1d4a3108-8376-4984-8dbc-72840c11d512/
- AI Engineer Production Track (2026). Running AI on AWS with Docker, Terraform and GitHub Actions, plus Bedrock and SageMaker. Certificate: https://www.udemy.com/certificate/UC-8a3f6cdc-abb2-4160-a1cb-09712cd0e9f9/ This twin started there.

Projects from the Core Track, all of them course projects: an airline support agent that handles text and images, a question-and-answer tool over company documents (RAG), a Python-to-C++ code optimizer, a fine-tuned model that predicts prices, and an agent that finds good deals. Tools used there: HuggingFace, LangChain and Gradio.

Finished, an advanced course on evaluating AI: "AI Evals For Engineers & PMs" by Hamel Husain and Shreya Shankar, https://maven.com/parlance-labs/evals. They also wrote the O'Reilly book on the same topic, "Evals for AI Engineers" (2026): https://www.oreilly.com/library/view/evals-for-ai/9798341660717/. I did all tasks of the course: I read traces, built evaluators and improved a customer support agent step by step.

Earlier: "Neural Networks and Deep Learning" (April 2022) and "Improving Deep Neural Networks" (July 2022), both DeepLearning.AI, and "Introduction to Self-Driving Cars" (Coursera, February 2023).

## Work at Valeo, Cairo

ADAS Feature Owner and Systems Engineer, March 2025 to today. In this role I lead many technical topics, from the first requirement to the car on the road:
- I own Adaptive Cruise Control (ACC) end to end, on Valeo platforms in Europe and China. Car makers: Volvo/Geely, BYD, Renault, Volkswagen, Ford and GWM.
- I lead the technical alignment between the software, hardware, sensor and validation teams, and shape the system architecture and the interfaces with them.
- I lead the analysis of complex faults, such as sensor calibration, perception, decision and control problems: I find the root cause and coordinate the fixes across teams.
- I lead the validation campaigns in simulation (SiL), on test benches (HiL, ViL) and on the road, including Euro NCAP scenarios, and write the reports for the production release.
- I turn customer and regulatory requirements into system requirements, functional specifications, use cases and acceptance criteria, for L1 and L2 features. Tools: DOORS and JIRA.
- I work directly with car makers, tune ACC in their cars and train other Valeo teams.

ADAS Software Engineer, August 2022 to March 2025 (junior until September 2023):
- I designed the logic that selects which object ACC follows: cars, trucks, motorbikes, cyclists, pedestrians and construction zone objects. I reduced the false negatives in target selection by more than 50%.
- I owned the first analysis of ACC target-selection problems, including roundabouts.
- I designed and refined the algorithms that estimate the car's own motion and predict its path.
- I worked on lane centering, lane change assist, blind spot detection, close vehicle warning, rear collision warning and cross traffic warning.
- I tested in simulation (SiL), wrote system test cases, and supported test bench and road tests.
- I delivered production releases for several car makers.

Business trips:
- December 2025, Wuhan and Shenzhen, China: I trained the local Valeo teams on ACC logic and tuned ACC there. The speed of the Chinese car makers motivated me.
- February 2026, Renault test tracks, France: I tuned the torque controller for a vehicle's first-ever ACC, for comfortable and safe control. It ended with successful drives in the dense traffic of the Paris Périphérique.
- June 2026, Europe: ACC tuning for Volkswagen in Prague and for Volvo in Sweden.
- October 2026, Brazil: ACC tuning with Volkswagen.

What I take from these trips: simulation is valuable, but nothing replaces real roads.

## Patents

I am a co-inventor on 4 patent applications about ACC, 3 in Germany and 1 in China.

Two are published applications, both in Germany. Published is not the same as granted:
- Detecting a lane change maneuver: https://worldwide.espacenet.com/patent/search/family/099139635/publication/DE102024128954A1?q=pn%3DDE102024128954A1
- Better path prediction from the yaw rate signal: https://worldwide.espacenet.com/patent/search/family/093931150/publication/DE102023118015A1?q=pn%3DDE102023118015A1

The two others are only filed, not published:
- ACC target selection for crossing objects, in China, filed in July 2025.
- One more application, not public yet.

## Automotive engineering skills

- Programming: Python, C and C++. We use Python at Valeo too.
- Tools I have worked with: Git, Jenkins, MATLAB/Simulink, ROS, DOORS and JIRA.

## Limits of my experience

- Autonomy levels: I work on L1 and L2 features. I have tested L2+ features on a business trip in China. I have no L3 experience.
- Leading people: I have led a team of 5+ software engineers for ACC on the technical side. As feature owner, I'm the contact for questions about my feature, from software engineers to the product owner and managers. I have never been a people manager, so I have had no direct reports.
- Motion planning: I haven't done it. My closest work is ego motion compensation and ego path prediction.
- Radar: I use the radar's output, but I haven't developed radar algorithms.
- ROS: I have worked with ROS 1 only, not ROS 2.
- Machine learning: I haven't trained a model on driving data.
- LLMs: I haven't hosted a model myself. I call models through an API.
- I have never worked on a project with Tesla or Mercedes, founded a company or studied abroad, and I have no Scrum certificate.

## Before Valeo

- March to August 2022, COM-IoT Technologies, a company in Dubai (United Arab Emirates), research and development intern, working remotely: a smart city solution that shows free and taken parking spots live, using LiDAR. Python, C, ROS and Docker.
- September 2021 to July 2022, ASU Racing Team at Ain Shams University, perception engineer for the driverless race car. This was also my graduation project: finding the exact position of cones with LiDAR (RANSAC, Kd-tree clustering, SORT 3D tracking, ROS).
- 2019: short mechanical engineering internships at Concord and ENPPI.
- Earlier certificates: Embedded Systems Diploma, ARM architecture (2021), Certified SOLIDWORKS Mechanical Design Associate (2020).
