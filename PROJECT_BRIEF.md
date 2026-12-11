# ProVenEthic: Project Brief

## 1. Overview
ProVenEthic is a skills-based professional platform that connects young
photographers with small and medium fashion retailers who need photography
help. Young people gain real, verified experience for their portfolios.
Businesses get affordable, trustworthy talent. This is a real working
product, not a prototype.

## 2. Focus (for now)
- Category: photography only
- Target businesses: small and medium fashion retailers
- Other categories (graphic design, web development, writing) come later

## 3. Problem
- Young photographers lack real client experience and proof of skill.
- Small fashion retailers can't afford agencies and can't tell who is good.

## 4. Users
- Photographers: young people building portfolios
- Businesses: fashion retailers posting photography projects
- Admin/mentor: reviews photographers and approves skill levels

## 5. Core features (MVP)
1. Sign up and log in (photographer, business, admin roles)
2. Photographer profile: bio, portfolio images, skill level, ratings
3. Skill assessment: practical task + portfolio review + mentor interview
4. Business can post an internship, volunteer opportunity, or project (shoot type, location, deadline, budget)
5. Photographers browse and apply to projects
6. Business accepts an applicant and marks the project complete
7. Two separate ratings after each project: skill rating and
   performance rating
8. Payments are agreed between the parties and recorded manually
   (free to use at first, no payment processing yet)

## 6. Out of scope (for now)
- Online payment processing
- Other skill categories
- Chat/messaging
- Mobile app

## 7. Tech stack
Python, Flask, SQLite, HTML, CSS, JavaScript. Hosted online once stable.

## 8. Data (main tables)
users, photographer_profiles, business_profiles, portfolio_items,
assessments, projects, applications, ratings

## 9. Main pages
Home, Sign up, Log in, Photographer dashboard, Business dashboard,
Post project, Browse projects, Project details, Profile, Admin review

## 10. Design and tone
Professional, trustworthy, clean. Simple navigation, mobile friendly.

## 11. Build order
1. Project setup and "hello world" Flask app
2. Database and schema
3. Sign up and log in
4. Profiles and portfolio upload
5. Post and browse projects
6. Applications and acceptance
7. Assessment and ratings
8. Admin review, polish, deploy

## 12. Success looks like
A real photographer and a real fashion business can both sign up,
complete one project together, and rate each other.
