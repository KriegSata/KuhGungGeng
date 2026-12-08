import {useEffect, useId, useRef, useState} from 'react';
import {ArrowDown, ArrowRight, BookOpen, Camera, History, Waves} from 'lucide-react';
import {bendLeg, clamp, legs, mix, plateHeight, plateWidth, smoothstep, stepTarget} from './crabGait';
import type {CrabPose, StageSize} from './crabGait';
import './overview.css';

const specimen = '/overview/blue-swimmer.webp';
const farewellMascot = '/overview/farewell-crab.webp';
const clawMask = '0,0 198,0 198,93 125,112 91,118 0,95';

export function OverviewSignoff({guide}: {guide: string}) {
  const brand = useRef<HTMLAnchorElement>(null);
  const [wave, setWave] = useState(false);

  useEffect(() => {
    const logo = brand.current;
    if (!logo || !window.IntersectionObserver) return;
    const observer = new IntersectionObserver(entries => {
      if (!entries.some(entry => entry.intersectionRatio >= .65)) return;
      setWave(true);
      observer.disconnect();
    }, {threshold: .65});
    observer.observe(logo);
    return () => observer.disconnect();
  }, []);

  return <a className="ov-signoff" href={guide} ref={brand} data-wave={wave || undefined}>
    <span className="ov-signoff-name">Shellfie</span>
    <span className="ov-signoff-mascot" aria-hidden="true">
      <img className="ov-mascot-body" src={farewellMascot} alt="" width="720" height="480" loading="lazy"/>
      <img className="ov-mascot-matching-claw" src={farewellMascot} alt="" width="720" height="480" loading="lazy"/>
    </span>
  </a>;
}

function WalkingCrab() {
  const id = useId().replace(/:/g, '');
  return <svg className="ov-crab" viewBox="0 0 396 264" aria-hidden="true">
    <defs>
      <image id={id + '-photo'} href={specimen} width="396" height="264"/>
      <clipPath id={id + '-body'}><path d="M84 125 Q106 89 143 79 Q167 56 198 58 Q231 56 255 78 Q292 87 312 125 L292 148 Q273 159 257 176 Q237 189 198 190 Q160 189 139 176 Q119 156 103 150Z"/></clipPath>
      <clipPath id={id + '-claws'}>
        <polygon points={clawMask}/>
        <polygon points={clawMask} transform={'translate(' + plateWidth + ' 0) scale(-1 1)'}/>
      </clipPath>
      {legs.map((leg, index) => {
        // Overlap the two pieces at the knee to cover the seam when it bends.
        const outerKnee = leg.knee.x < leg.hip.x;
        const leftEdge = leg.knee.x - 6;
        const rightEdge = leg.knee.x + 6;
        return <g key={index}>
          <clipPath id={id + '-leg-' + index}><polygon points={leg.mask}/></clipPath>
          <clipPath id={id + '-upper-' + index}>
            <rect x={outerKnee ? leftEdge : 0} width={outerKnee ? plateWidth - leftEdge : rightEdge} height={plateHeight}/>
          </clipPath>
          <clipPath id={id + '-lower-' + index}>
            <rect x={outerKnee ? 0 : leftEdge} width={outerKnee ? rightEdge : plateWidth - leftEdge} height={plateHeight}/>
          </clipPath>
        </g>;
      })}
      <filter id={id + '-etch'} colorInterpolationFilters="sRGB">
        <feColorMatrix type="saturate" values="0"/>
        <feConvolveMatrix order="3" kernelMatrix="-1 -1 -1 -1 8 -1 -1 -1 -1" preserveAlpha="true"/>
        <feColorMatrix values="0 0 0 0 1   0 0 0 0 .92   0 0 0 0 .73   3 0 0 0 0"/>
        <feComposite in2="SourceAlpha" operator="in"/>
      </filter>
      <g id={id + '-rig'}>
        {legs.map((_, index) =>
          <g key={index} data-crab-leg="">
            <g data-lower-leg="" clipPath={'url(#' + id + '-leg-' + index + ')'}>
              <use href={'#' + id + '-photo'} clipPath={'url(#' + id + '-lower-' + index + ')'}/>
            </g>
            <g data-upper-leg="" clipPath={'url(#' + id + '-leg-' + index + ')'}>
              <use href={'#' + id + '-photo'} clipPath={'url(#' + id + '-upper-' + index + ')'}/>
            </g>
          </g>)}
        <use href={'#' + id + '-photo'} clipPath={'url(#' + id + '-claws)'}/>
        <use href={'#' + id + '-photo'} clipPath={'url(#' + id + '-body)'}/>
      </g>
    </defs>
    <use className="ov-natural" href={'#' + id + '-rig'}/>
    <use className="ov-etching" href={'#' + id + '-rig'} filter={'url(#' + id + '-etch)'}/>
  </svg>;
}

// The stops are spaced by the actual chapters, so wrapping text and resizing
// never detach the guide from the section it describes.
const poses = [
  {x: 73, phoneX: 63, y: 48, turn: -10, size: 1},
  {x: 27, phoneX: 37, y: 49, turn: 6, size: 1.06},
  {x: 73, phoneX: 63, y: 49, turn: -4, size: .85},
  {x: 27, phoneX: 37, y: 50, turn: 10, size: .86},
];

function useCrabWalk() {
  const story = useRef<HTMLElement>(null);
  useEffect(() => {
    const root = story.current;
    if (!root || !window.matchMedia) return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const phone = window.matchMedia('(max-width: 720px)');
    const chapters = Array.from(root.querySelectorAll<HTMLElement>('.ov-chapter'));
    const stage = root.querySelector<HTMLElement>('.ov-stage')!;
    const specimenFrame = stage.querySelector<HTMLElement>('.ov-specimen')!;
    const joints = Array.from(stage.querySelectorAll('[data-crab-leg]'), leg => ({
      upper: leg.querySelector('[data-upper-leg]')!,
      lower: leg.querySelector('[data-lower-leg]')!,
    }));
    let frame = 0;
    let start = 0;
    let stops: number[] = [];
    let stageSize: StageSize;

    function paint() {
      frame = 0;
      if (reduced.matches) return;
      const distance = window.scrollY - start;
      let i = 0;
      while (i < stops.length - 2 && distance >= stops[i + 1]) i++;
      const t = clamp((distance - stops[i]) / Math.max(1, stops[i + 1] - stops[i]));
      const eased = smoothstep(t);
      const from = poses[i];
      const to = poses[i + 1];
      const compact = phone.matches;
      const cycles = compact ? 5 : 9;
      const phase = eased * Math.PI * 2 * cycles;
      const groundPose = (position: number): CrabPose => ({
        x: compact ? mix(from.phoneX, to.phoneX, position) : mix(from.x, to.x, position),
        y: mix(from.y, to.y, position) - Math.sin(Math.PI * position) * (compact ? 3 : 7),
        turn: mix(from.turn, to.turn, position),
        size: mix(from.size, to.size, position),
      });
      // Slightly accelerate on the push and slow through the weight transfer.
      const pose = groundPose(eased - .22 * Math.sin(phase * 2) / (Math.PI * 4 * cycles));
      const support = Math.sin(phase);
      pose.y -= support ** 2 * .65;
      pose.turn += support * 1.4;
      stage.style.setProperty('--walk-x', pose.x + '%');
      stage.style.setProperty('--walk-y', pose.y + '%');
      stage.style.setProperty('--heading', pose.turn + 'deg');
      stage.style.setProperty('--size', String(pose.size));
      joints.forEach(({upper, lower}, index) => {
        const leg = legs[index];
        const target = stepTarget(leg, eased, cycles, pose, stageSize, groundPose);
        const [upperMatrix, lowerMatrix] = bendLeg(leg, target);
        upper.setAttribute('transform', upperMatrix);
        lower.setAttribute('transform', lowerMatrix);
      });
      const progress = i + t;
      stage.style.setProperty('--plate', String(clamp((.72 - Math.abs(progress - 1)) * 2.8)));
      stage.style.setProperty('--camera', String(clamp((.68 - Math.abs(progress - 2)) * 3)));
      stage.style.setProperty('--shore', String(clamp(1 - progress * 1.6)));
      stage.style.setProperty('--trail', String(clamp(progress * 4) * clamp((.85 - progress) * 3)));
    }
    function refresh() {
      start = root!.getBoundingClientRect().top + window.scrollY;
      stops = chapters.map(chapter => chapter.offsetTop - chapters[0].offsetTop);
      stageSize = {width: stage.clientWidth, height: stage.clientHeight, specimenWidth: specimenFrame.offsetWidth};
      schedule();
    }
    function schedule() {
      if (!frame && !reduced.matches) frame = requestAnimationFrame(paint);
    }
    const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(refresh);
    observer?.observe(root);
    chapters.forEach(chapter => observer?.observe(chapter));
    refresh();
    window.addEventListener('scroll', schedule, {passive: true});
    window.addEventListener('resize', refresh);
    reduced.addEventListener('change', refresh);
    return () => {
      observer?.disconnect();
      cancelAnimationFrame(frame);
      window.removeEventListener('scroll', schedule);
      window.removeEventListener('resize', refresh);
      reduced.removeEventListener('change', refresh);
    };
  }, []);
  return story;
}

export default function Overview({guide, photoTips, observations}: {guide: string; photoTips: string; observations: string}) {
  const story = useCrabWalk();
  const marks = useRef<HTMLElement>(null);
  function followCrab() {
    const title = marks.current?.querySelector('h2');
    title?.focus({preventScroll: true});
    marks.current?.scrollIntoView({behavior: window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ? 'instant' : 'smooth'});
  }
  return <article ref={story} className="ov-story" aria-label="Overview">
    <div className="ov-stage" aria-hidden="true">
      <div className="ov-mobile-shore"/>
      <div className="ov-tracks"><i/><i/><i/><i/><i/></div>
      <div className="ov-traveller">
        <div className="ov-specimen">
          <div className="ov-viewfinder"><i/><i/><i/><i/></div>
          <WalkingCrab/>
          <span className="ov-paddle-label">Swimming paddle</span>
        </div>
      </div>
    </div>
    <div className="ov-chapters">
      <section className="ov-chapter ov-shore">
        <div className="ov-copy">
          <span className="ov-kicker"><Waves size={22}/> Philippine crab field guide</span>
          <h1>Meet the crabs<br/><em>of the Philippines.</em></h1>
          <p>Follow a blue swimming crab along the shore. Take a closer look, then try identifying a crab you’ve seen.</p>
          <div className="ov-actions"><a className="ov-action" href={guide}>Open field guide <ArrowRight/></a>
            <button className="ov-follow" onClick={followCrab}><ArrowDown/> Follow the crab</button></div>
        </div>
        <img className="ov-still" src={specimen} alt="Blue swimming crab seen from above"/>
        <span className="ov-credit">Blue swimming crab <i>Portunus pelagicus</i></span>
      </section>
      <section className="ov-chapter ov-marks" ref={marks}>
        <div className="ov-copy">
          <span className="ov-kicker"><BookOpen size={19}/> Field marks</span>
          <h2 tabIndex={-1}>Look at<br/><em>the paddles.</em></h2>
          <p>Trace the last pair of legs to their flat, oval tips. These swimming paddles are a feature you can look for in your own photo.</p>
          <a className="ov-text-link" href={guide + '/portunus-pelagicus'}>Meet the blue swimming crab <ArrowRight/></a>
        </div>
        <img className="ov-still" src={specimen} alt="The flattened rear legs end in oval swimming paddles"/>
      </section>
      <section className="ov-chapter ov-camera">
        <div className="ov-copy">
          <span className="ov-kicker"><Camera size={19}/> Photo tips</span>
          <h2>Leave room<br/><em>for the claws.</em></h2>
          <p>Keep the whole crab in frame, from the tips of its claws to its back legs. Photograph from above when you can, keeping a safe distance.</p>
          <a className="ov-text-link" href={photoTips}>See the photo tips <ArrowRight/></a>
        </div>
        <img className="ov-still" src={specimen} alt="Whole crab with space around the claws and legs"/>
      </section>
      <section className="ov-chapter ov-journal">
        <div className="ov-copy">
          <span className="ov-kicker"><History size={19}/> My observations</span>
          <h2>Keep your<br/><em>sightings.</em></h2>
          <p>Identify a photo in the field guide. Return to My observations to revisit your result and compare the suggested species.</p>
          <div className="ov-actions"><a className="ov-action" href={guide}>Identify a photo <Camera/></a>
            <a className="ov-text-link" href={observations}>My observations <ArrowRight/></a></div>
        </div>
        <img className="ov-still" src={specimen} alt=""/>
      </section>
    </div>
  </article>;
}
